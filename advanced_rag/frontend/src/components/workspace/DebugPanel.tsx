/**
 * DebugPanel — Retrieval debug overlay for developers.
 * Shows chunk scores, embedding similarity, token usage, and timing.
 * Toggled via a button in the chat panel header.
 */

import { Box, Typography, Chip, LinearProgress, alpha, IconButton, Collapse } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  BugReportRounded,
  Speed,
  Memory,
  DataObject,
  Close,
} from '@mui/icons-material';
import { useWorkspaceStore } from '@/stores/useWorkspaceStore';
import type { Citation } from '@/types/query';

interface DebugPanelProps {
  open: boolean;
  onClose: () => void;
  citations: Citation[];
  retrievalTimeMs?: number | null;
  generationTimeMs?: number | null;
  totalTimeMs?: number | null;
  confidenceScore?: number | null;
  confidenceLevel?: string | null;
  hallucinationRisk?: string | null;
}

export default function DebugPanel({
  open,
  onClose,
  citations,
  retrievalTimeMs,
  generationTimeMs,
  totalTimeMs,
  confidenceScore,
  confidenceLevel,
  hallucinationRisk,
}: DebugPanelProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const border = isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.06)';

  const riskColor = hallucinationRisk === 'low'
    ? theme.palette.success.main
    : hallucinationRisk === 'medium'
      ? theme.palette.warning.main
      : theme.palette.error.main;

  const confidenceColor = confidenceLevel === 'high'
    ? theme.palette.success.main
    : confidenceLevel === 'medium'
      ? theme.palette.warning.main
      : theme.palette.error.main;

  return (
    <Collapse in={open}>
      <Box
        sx={{
          mx: 1.5, mb: 1,
          p: 1.25,
          borderRadius: '8px',
          border: `1px solid ${border}`,
          bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.02)',
          backdropFilter: 'blur(8px)',
        }}
      >
        {/* Header */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 1 }}>
          <BugReportRounded sx={{ fontSize: 14, color: theme.palette.warning.main }} />
          <Typography sx={{ fontSize: '0.62rem', fontWeight: 700, color: theme.palette.warning.main, letterSpacing: '0.05em', textTransform: 'uppercase', flex: 1 }}>
            Retrieval Debug
          </Typography>
          <IconButton size="small" onClick={onClose} sx={{ p: 0, color: 'text.disabled' }}>
            <Close sx={{ fontSize: 12 }} />
          </IconButton>
        </Box>

        {/* Timing row */}
        <Box sx={{ display: 'flex', gap: 0.5, mb: 1, flexWrap: 'wrap' }}>
          {retrievalTimeMs != null && (
            <Chip icon={<Speed sx={{ fontSize: '11px !important' }} />} label={`Retrieval: ${retrievalTimeMs}ms`} size="small"
              sx={{ height: 18, fontSize: '0.54rem', fontWeight: 600, bgcolor: alpha(theme.palette.info.main, 0.08), color: theme.palette.info.main, '& .MuiChip-icon': { color: 'inherit' } }} />
          )}
          {generationTimeMs != null && (
            <Chip icon={<Memory sx={{ fontSize: '11px !important' }} />} label={`Generation: ${generationTimeMs}ms`} size="small"
              sx={{ height: 18, fontSize: '0.54rem', fontWeight: 600, bgcolor: alpha('#A78BFA', 0.08), color: '#A78BFA', '& .MuiChip-icon': { color: 'inherit' } }} />
          )}
          {totalTimeMs != null && (
            <Chip label={`Total: ${totalTimeMs}ms`} size="small"
              sx={{ height: 18, fontSize: '0.54rem', fontWeight: 600, bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)' }} />
          )}
        </Box>

        {/* Confidence + Hallucination */}
        {(confidenceScore != null || hallucinationRisk) && (
          <Box sx={{ display: 'flex', gap: 0.5, mb: 1, flexWrap: 'wrap' }}>
            {confidenceScore != null && (
              <Box sx={{ flex: 1, minWidth: 100 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 0.25 }}>
                  <Typography sx={{ fontSize: '0.52rem', fontWeight: 600, color: confidenceColor }}>
                    Confidence: {(confidenceScore * 100).toFixed(0)}%
                  </Typography>
                </Box>
                <LinearProgress
                  variant="determinate"
                  value={confidenceScore * 100}
                  sx={{
                    height: 3, borderRadius: 2,
                    bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)',
                    '& .MuiLinearProgress-bar': { bgcolor: confidenceColor, borderRadius: 2 },
                  }}
                />
              </Box>
            )}
            {hallucinationRisk && (
              <Chip
                label={`Hallucination: ${hallucinationRisk}`}
                size="small"
                sx={{
                  height: 18, fontSize: '0.52rem', fontWeight: 700,
                  bgcolor: alpha(riskColor, 0.1),
                  color: riskColor,
                  textTransform: 'uppercase',
                }}
              />
            )}
          </Box>
        )}

        {/* Chunk scores */}
        {citations.length > 0 && (
          <>
            <Typography sx={{ fontSize: '0.54rem', fontWeight: 700, color: 'text.disabled', mb: 0.5, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
              Chunks Retrieved ({citations.length})
            </Typography>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.4 }}>
              {citations.map((c, i) => (
                <Box
                  key={i}
                  sx={{
                    display: 'flex', alignItems: 'center', gap: 0.75,
                    p: 0.5, borderRadius: '4px',
                    bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.02)',
                  }}
                >
                  <DataObject sx={{ fontSize: 10, color: 'text.disabled' }} />
                  <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Typography sx={{ fontSize: '0.52rem', color: 'text.secondary', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {c.text_snippet.slice(0, 60)}…
                    </Typography>
                  </Box>
                  <Typography sx={{ fontSize: '0.52rem', fontWeight: 700, color: theme.palette.success.main, flexShrink: 0 }}>
                    {(c.score * 100).toFixed(1)}%
                  </Typography>
                  {c.page_number && (
                    <Chip label={`p.${c.page_number}`} size="small"
                      sx={{ height: 14, fontSize: '0.46rem', bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)' }} />
                  )}
                </Box>
              ))}
            </Box>
          </>
        )}
      </Box>
    </Collapse>
  );
}
