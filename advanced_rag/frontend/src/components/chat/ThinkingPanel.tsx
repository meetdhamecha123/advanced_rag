/**
 * ThinkingPanel — collapsible panel showing real-time agent thinking steps.
 * 
 * Displays each agent's activity as it happens, similar to Claude's
 * "Thinking..." UI. Steps appear with animations and auto-collapse
 * once the answer starts streaming.
 */

import { useState, useEffect } from 'react';
import {
  Box,
  Typography,
  Collapse,
  IconButton,
  alpha,
  Chip,
  LinearProgress,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  ExpandMore,
  ExpandLess,
  AutoAwesomeRounded,
} from '@mui/icons-material';

export interface ThinkingStep {
  agent: string;
  step: string;
  icon: string;
  elapsed_ms?: number;
  provider?: string;
  model?: string;
}

interface ThinkingPanelProps {
  steps: ThinkingStep[];
  isActive: boolean;      // True while agents are still working
  defaultExpanded?: boolean;
}

const AGENT_COLORS: Record<string, string> = {
  intent_parser: '#e11d48', // Rose
  router: '#7c3aed',       // Purple
  reasoning: '#2563eb',    // Blue
  decomposition: '#0891b2', // Cyan
  retrieval: '#059669',    // Green
  synthesis: '#d97706',    // Amber
  validator: '#16a34a',    // Emerald
  orchestrator: '#dc2626', // Red
  moa: '#ec4899',          // Pink — Mixture of Agents
  reflection: '#8b5cf6',   // Violet — Self-Reflection
};

/** Canonical pipeline order. Stages the backend hasn't reported yet render as
 *  "pending" so the user sees the SHAPE of the pipeline from the first frame
 *  rather than watching rows appear from nowhere. */
const PIPELINE: { agent: string; label: string }[] = [
  { agent: 'intent_parser', label: 'Intent' },
  { agent: 'router', label: 'Route' },
  { agent: 'reasoning', label: 'Reasoning' },
  { agent: 'decomposition', label: 'Decompose' },
  { agent: 'retrieval', label: 'Retrieval' },
  { agent: 'synthesis', label: 'Synthesis' },
  { agent: 'validator', label: 'Validation' },
];

const prettyAgent = (a: string) =>
  a.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

/** Sub-second → ms, under a minute → one decimal, beyond that → m/s.
 *  ("127.4s" is a duration nobody reads at a glance.) */
const fmtMs = (ms?: number) => {
  if (ms == null) return '';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const total = Math.round(ms / 1000);
  return `${Math.floor(total / 60)}m ${String(total % 60).padStart(2, '0')}s`;
};

export default function ThinkingPanel({
  steps,
  isActive,
  defaultExpanded = true,
}: ThinkingPanelProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [expanded, setExpanded] = useState(defaultExpanded);

  // Auto-collapse when agents finish and answer starts
  useEffect(() => {
    if (!isActive && steps.length > 0) {
      const timer = setTimeout(() => setExpanded(false), 800);
      return () => clearTimeout(timer);
    }
  }, [isActive, steps.length]);

  if (steps.length === 0 && !isActive) return null;

  const totalTime = steps.reduce((sum, s) => sum + (s.elapsed_ms || 0), 0);

  // Merge the reported steps onto the canonical pipeline so the panel shows the
  // full sequence with unreached stages greyed out, instead of rows materialising
  // one by one with no sense of what's still to come.
  //
  // Any agent the backend reports that ISN'T in PIPELINE (e.g. moa, reflection, or
  // a re-synthesis pass) is appended in arrival order rather than dropped — the
  // canonical list is a display hint, never a filter that could hide real work.
  const byAgent = new Map<string, ThinkingStep[]>();
  for (const s of steps) {
    const list = byAgent.get(s.agent);
    if (list) list.push(s);
    else byAgent.set(s.agent, [s]);
  }

  type RailNode = {
    agent: string; label: string; step: string; icon: string;
    elapsed_ms?: number; model?: string; done: boolean; running: boolean;
  };

  const lastReportedAgent = steps.length ? steps[steps.length - 1].agent : null;
  const rail: RailNode[] = [];

  for (const stage of PIPELINE) {
    const got = byAgent.get(stage.agent);
    if (got?.length) {
      // Show every occurrence — a re-synthesis retry is meaningful, not noise.
      got.forEach((s) => rail.push({
        agent: stage.agent, label: stage.label, step: s.step, icon: s.icon,
        elapsed_ms: s.elapsed_ms, model: s.model, done: true,
        running: isActive && stage.agent === lastReportedAgent,
      }));
      byAgent.delete(stage.agent);
    } else {
      rail.push({
        agent: stage.agent, label: stage.label, step: '', icon: '',
        done: false, running: false,
      });
    }
  }

  // Anything the backend reported outside the canonical pipeline.
  for (const [agent, list] of byAgent) {
    list.forEach((s) => rail.push({
      agent, label: prettyAgent(agent), step: s.step, icon: s.icon,
      elapsed_ms: s.elapsed_ms, model: s.model, done: true,
      running: isActive && agent === lastReportedAgent,
    }));
  }

  const doneCount = rail.filter((n) => n.done).length;
  const currentLabel = rail.find((n) => n.running)?.label ?? null;

  return (
    // Visual language matched to the Agent surface's reasoning timeline: a neutral
    // outlined card (not a primary-tinted block), a sparkle that pulses while working,
    // and a shimmering "Thinking…" title that settles into "Reasoning · N steps".
    <Box
      sx={{
        mb: 1.5,
        borderRadius: 2.5,
        overflow: 'hidden',
        border: `1px solid ${isActive
          ? alpha(theme.palette.primary.main, 0.35)
          : alpha(theme.palette.text.primary, isDark ? 0.12 : 0.1)}`,
        bgcolor: alpha(theme.palette.text.primary, isDark ? 0.03 : 0.015),
        transition: 'border-color .35s ease',
      }}
    >
      {/* Header — clickable to toggle */}
      <Box
        onClick={() => setExpanded(!expanded)}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 1.35,
          py: 0.85,
          cursor: 'pointer',
          userSelect: 'none',
          '&:hover': { bgcolor: alpha(theme.palette.text.primary, 0.03) },
        }}
      >
        <AutoAwesomeRounded
          sx={{
            fontSize: 16,
            flexShrink: 0,
            color: 'primary.main',
            ...(isActive && {
              animation: 'spark 1.6s ease-in-out infinite',
              '@keyframes spark': {
                '0%,100%': { opacity: 0.45, transform: 'scale(0.9)' },
                '50%': { opacity: 1, transform: 'scale(1.1)' },
              },
            }),
          }}
        />
        {isActive ? (
          <Typography
            sx={{
              fontSize: 12.5,
              fontWeight: 700,
              background: `linear-gradient(90deg, ${theme.palette.text.disabled} 20%, ${theme.palette.primary.main} 50%, ${theme.palette.text.disabled} 80%)`,
              backgroundSize: '200% 100%',
              WebkitBackgroundClip: 'text',
              WebkitTextFillColor: 'transparent',
              animation: 'shimmer 2s linear infinite',
              '@keyframes shimmer': {
                '0%': { backgroundPosition: '200% 0' },
                '100%': { backgroundPosition: '-200% 0' },
              },
            }}
          >
            {currentLabel ? `${currentLabel}…` : 'Thinking…'}
          </Typography>
        ) : (
          // Same collapsed summary the Agent shows: "Reasoning · 16 steps".
          <Typography variant="caption" sx={{ fontWeight: 600, color: 'text.secondary', fontSize: 12.5 }}>
            Reasoning
            <Box component="span" sx={{ color: 'text.disabled', fontWeight: 500 }}>
              {` · ${doneCount} step${doneCount === 1 ? '' : 's'}`}
            </Box>
          </Typography>
        )}
        <Box sx={{ flex: 1 }} />
        {/* Duration only — the old "7/8 stages" chip counted pipeline slots, so a stage
            that legitimately didn't run (no decomposition needed) read as a failure. */}
        {!isActive && totalTime > 0 && (
          <Typography variant="caption" sx={{ color: 'text.disabled', fontSize: 11.5, mr: 0.25 }}>
            {fmtMs(totalTime)}
          </Typography>
        )}
        <IconButton size="small" sx={{ p: 0.2 }}>
          {expanded ? (
            <ExpandLess sx={{ fontSize: 16, color: theme.palette.text.disabled }} />
          ) : (
            <ExpandMore sx={{ fontSize: 16, color: theme.palette.text.disabled }} />
          )}
        </IconButton>
      </Box>

      {/* Loading bar when active */}
      {isActive && (
        <LinearProgress
          sx={{
            height: 1.5,
            bgcolor: 'transparent',
            '& .MuiLinearProgress-bar': {
              bgcolor: theme.palette.primary.main,
            },
          }}
        />
      )}

      {/* Steps list */}
      <Collapse in={expanded} timeout={300}>
        <Box sx={{ px: 1.5, pb: 1.25, pt: 0.75 }}>
          {rail.map((node, i) => {
            const color = AGENT_COLORS[node.agent] || theme.palette.primary.main;
            const isLast = i === rail.length - 1;
            return (
              <Box key={`${node.agent}-${i}`} sx={{ display: 'flex', gap: 1.15, minHeight: 26 }}>
                {/* Rail: marker + connector. The connector is what turns a list of
                    rows into a visibly ordered pipeline. */}
                <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', flexShrink: 0 }}>
                  <Box
                    sx={{
                      width: 15, height: 15, borderRadius: '50%', mt: '3px',
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      fontSize: '0.55rem', lineHeight: 1,
                      border: `1.5px solid ${node.done ? color : alpha(theme.palette.text.disabled, 0.35)}`,
                      bgcolor: node.done ? alpha(color, 0.14) : 'transparent',
                      color: node.done ? color : theme.palette.text.disabled,
                      transition: 'all .25s',
                      ...(node.running && {
                        animation: 'stagePulse 1.1s ease-in-out infinite',
                        '@keyframes stagePulse': {
                          '0%,100%': { boxShadow: `0 0 0 0 ${alpha(color, 0.5)}` },
                          '50%': { boxShadow: `0 0 0 4px ${alpha(color, 0)}` },
                        },
                      }),
                    }}
                  >
                    {node.done ? node.icon || '•' : ''}
                  </Box>
                  {!isLast && (
                    <Box sx={{
                      width: 1.5, flex: 1, minHeight: 10, my: '2px',
                      bgcolor: node.done
                        ? alpha(color, 0.3)
                        : alpha(theme.palette.text.disabled, 0.15),
                      transition: 'background-color .25s',
                    }} />
                  )}
                </Box>

                {/* Stage body */}
                <Box sx={{
                  flex: 1, minWidth: 0, pb: isLast ? 0 : 0.6,
                  opacity: node.done ? 1 : 0.45,
                  transition: 'opacity .25s',
                }}>
                  <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.75, flexWrap: 'wrap' }}>
                    <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, color, lineHeight: 1.5 }}>
                      {node.label}
                    </Typography>
                    {node.elapsed_ms != null && node.elapsed_ms > 0 && (
                      <Typography sx={{
                        fontSize: '0.58rem', color: alpha(theme.palette.text.secondary, 0.6),
                        whiteSpace: 'nowrap',
                      }}>
                        {fmtMs(node.elapsed_ms)}
                      </Typography>
                    )}
                    {node.model && (
                      <Chip
                        label={node.model}
                        size="small"
                        sx={{
                          height: 15, fontSize: '0.52rem', borderRadius: '4px',
                          bgcolor: alpha(color, 0.1),
                          color: alpha(theme.palette.text.secondary, 0.8),
                          '& .MuiChip-label': { px: 0.5 },
                        }}
                      />
                    )}
                  </Box>
                  {node.step && (
                    <Typography sx={{
                      fontSize: '0.66rem', lineHeight: 1.5,
                      color: theme.palette.text.secondary,
                      wordBreak: 'break-word',
                    }}>
                      {node.step}
                    </Typography>
                  )}
                </Box>
              </Box>
            );
          })}
        </Box>
      </Collapse>
    </Box>
  );
}
