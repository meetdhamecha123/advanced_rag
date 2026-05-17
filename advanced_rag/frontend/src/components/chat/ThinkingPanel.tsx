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
  Psychology,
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

  return (
    <Box
      sx={{
        mb: 1.5,
        borderRadius: '12px',
        overflow: 'hidden',
        border: `1px solid ${alpha(theme.palette.primary.main, isDark ? 0.2 : 0.15)}`,
        bgcolor: isDark
          ? alpha(theme.palette.primary.main, 0.04)
          : alpha(theme.palette.primary.main, 0.02),
        transition: 'all 0.3s ease',
      }}
    >
      {/* Header — clickable to toggle */}
      <Box
        onClick={() => setExpanded(!expanded)}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 1.5,
          py: 0.8,
          cursor: 'pointer',
          userSelect: 'none',
          '&:hover': {
            bgcolor: alpha(theme.palette.primary.main, 0.06),
          },
        }}
      >
        <Psychology
          sx={{
            fontSize: 16,
            color: theme.palette.primary.main,
            animation: isActive ? 'pulse 1.5s ease-in-out infinite' : 'none',
            '@keyframes pulse': {
              '0%, 100%': { opacity: 1 },
              '50%': { opacity: 0.4 },
            },
          }}
        />
        <Typography
          variant="caption"
          sx={{
            fontWeight: 600,
            color: theme.palette.primary.main,
            fontSize: '0.72rem',
            letterSpacing: '0.02em',
          }}
        >
          {isActive ? 'Thinking...' : `Thought for ${(totalTime / 1000).toFixed(1)}s`}
        </Typography>
        <Box sx={{ flex: 1 }} />
        <Chip
          label={`${steps.length} step${steps.length !== 1 ? 's' : ''}`}
          size="small"
          sx={{
            height: 18,
            fontSize: '0.62rem',
            bgcolor: alpha(theme.palette.primary.main, 0.08),
            color: theme.palette.primary.main,
            '& .MuiChip-label': { px: 0.6 },
          }}
        />
        <IconButton size="small" sx={{ p: 0.2 }}>
          {expanded ? (
            <ExpandLess sx={{ fontSize: 16, color: theme.palette.text.secondary }} />
          ) : (
            <ExpandMore sx={{ fontSize: 16, color: theme.palette.text.secondary }} />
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
        <Box sx={{ px: 1.5, pb: 1, pt: 0.5 }}>
          {steps.map((step, i) => (
            <Box
              key={i}
              sx={{
                display: 'flex',
                alignItems: 'flex-start',
                gap: 1,
                py: 0.4,
                animation: 'fadeSlideIn 0.3s ease-out',
                animationDelay: `${i * 50}ms`,
                animationFillMode: 'both',
                '@keyframes fadeSlideIn': {
                  from: { opacity: 0, transform: 'translateX(-8px)' },
                  to: { opacity: 1, transform: 'translateX(0)' },
                },
              }}
            >
              {/* Agent icon */}
              <Typography sx={{ fontSize: '0.8rem', lineHeight: '20px', minWidth: 18 }}>
                {step.icon}
              </Typography>

              {/* Step description */}
              <Typography
                variant="caption"
                sx={{
                  fontSize: '0.7rem',
                  lineHeight: '20px',
                  color: theme.palette.text.secondary,
                  flex: 1,
                }}
              >
                <Box
                  component="span"
                  sx={{
                    fontWeight: 600,
                    color: AGENT_COLORS[step.agent] || theme.palette.text.primary,
                    textTransform: 'capitalize',
                    mr: 0.5,
                  }}
                >
                  {step.agent}
                </Box>
                — {step.step}
              </Typography>

              {/* Timing badge */}
              {step.elapsed_ms != null && step.elapsed_ms > 0 && (
                <Typography
                  variant="caption"
                  sx={{
                    fontSize: '0.6rem',
                    color: alpha(theme.palette.text.secondary, 0.6),
                    whiteSpace: 'nowrap',
                    lineHeight: '20px',
                  }}
                >
                  {step.elapsed_ms < 1000
                    ? `${Math.round(step.elapsed_ms)}ms`
                    : `${(step.elapsed_ms / 1000).toFixed(1)}s`}
                </Typography>
              )}

              {/* Provider/model badge */}
              {step.provider && (
                <Chip
                  label={step.model ? `${step.provider}/${step.model}` : step.provider}
                  size="small"
                  sx={{
                    height: 16,
                    fontSize: '0.55rem',
                    bgcolor: alpha(AGENT_COLORS[step.agent] || theme.palette.primary.main, 0.1),
                    color: alpha(theme.palette.text.secondary, 0.7),
                    '& .MuiChip-label': { px: 0.5 },
                    borderRadius: '4px',
                  }}
                />
              )}
            </Box>
          ))}

          {/* Active step indicator */}
          {isActive && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                py: 0.4,
              }}
            >
              <Box
                sx={{
                  display: 'flex',
                  gap: 0.3,
                  ml: 0.3,
                }}
              >
                {[0, 1, 2].map((i) => (
                  <Box
                    key={i}
                    sx={{
                      width: 4,
                      height: 4,
                      borderRadius: '50%',
                      bgcolor: theme.palette.primary.main,
                      animation: 'dotPulse 1.2s ease-in-out infinite',
                      animationDelay: `${i * 0.15}s`,
                      '@keyframes dotPulse': {
                        '0%, 80%, 100%': { opacity: 0.3 },
                        '40%': { opacity: 1 },
                      },
                    }}
                  />
                ))}
              </Box>
              <Typography
                variant="caption"
                sx={{
                  fontSize: '0.65rem',
                  color: alpha(theme.palette.text.secondary, 0.5),
                  fontStyle: 'italic',
                }}
              >
                Processing...
              </Typography>
            </Box>
          )}
        </Box>
      </Collapse>
    </Box>
  );
}
