/**
 * ConfidenceBadge — displays the answer confidence score from the backend.
 *
 * Shows a colored chip with level + score, and a tooltip with the full
 * explanation and hallucination risk level.
 */

import { Tooltip, Chip, Box, Typography } from '@mui/material';
import { alpha } from '@mui/material/styles';
import {
  CheckCircleOutlined,
  RemoveCircleOutlined,
  WarningAmber,
} from '@mui/icons-material';
import type { ConfidenceLevel, HallucinationRisk } from '@/types/query';

interface ConfidenceBadgeProps {
  score: number;
  level: ConfidenceLevel;
  hallucination_risk: HallucinationRisk;
  reason?: string | null;
  compact?: boolean; // true = icon only, false = icon + text
}

const LEVEL_CONFIG = {
  high: {
    label: 'High Confidence',
    shortLabel: 'High',
    color: '#10B981',
    Icon: CheckCircleOutlined,
    riskColor: '#10B981',
  },
  medium: {
    label: 'Medium Confidence',
    shortLabel: 'Medium',
    color: '#F59E0B',
    Icon: RemoveCircleOutlined,
    riskColor: '#F59E0B',
  },
  low: {
    label: 'Low Confidence',
    shortLabel: 'Low',
    color: '#EF4444',
    Icon: WarningAmber,
    riskColor: '#EF4444',
  },
} as const;

const RISK_LABEL: Record<HallucinationRisk, string> = {
  low: 'Low hallucination risk',
  medium: 'Medium hallucination risk',
  high: 'High hallucination risk — verify answer',
};

export default function ConfidenceBadge({
  score,
  level,
  hallucination_risk,
  reason,
  compact = false,
}: ConfidenceBadgeProps) {
  // Backend sends level as uppercase ("HIGH"/"MEDIUM"/"LOW") — normalize.
  const normalizedLevel = (level?.toLowerCase() ?? 'medium') as keyof typeof LEVEL_CONFIG;
  const cfg = LEVEL_CONFIG[normalizedLevel] ?? LEVEL_CONFIG.medium;
  const { Icon } = cfg;
  const pct = Math.round(score * 100);

  const tooltipContent = (
    <Box sx={{ maxWidth: 280 }}>
      <Typography sx={{ fontSize: '0.78rem', fontWeight: 700, mb: 0.5 }}>
        {cfg.label} ({pct}%)
      </Typography>
      <Typography sx={{ fontSize: '0.72rem', color: cfg.riskColor, mb: 0.75 }}>
        {RISK_LABEL[hallucination_risk]}
      </Typography>
      {reason && (
        <Typography sx={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.7)', lineHeight: 1.5 }}>
          {reason}
        </Typography>
      )}
    </Box>
  );

  return (
    <Tooltip title={tooltipContent} arrow placement="top">
      <Chip
        icon={<Icon sx={{ fontSize: '14px !important', color: `${cfg.color} !important` }} />}
        label={
          compact ? `${pct}%` : `${cfg.shortLabel} · ${pct}%`
        }
        size="small"
        sx={{
          height: 22,
          fontSize: '0.68rem',
          fontWeight: 700,
          bgcolor: alpha(cfg.color, 0.10),
          color: cfg.color,
          border: `1px solid ${alpha(cfg.color, 0.25)}`,
          cursor: 'help',
          '& .MuiChip-label': { px: 0.75 },
          '&:hover': { bgcolor: alpha(cfg.color, 0.18) },
          transition: 'background 0.15s',
        }}
      />
    </Tooltip>
  );
}
