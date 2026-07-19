/**
 * CitationCard — expandable source attribution card shown below AI messages.
 * Shows: document name, page number, relevance score bar, and a text snippet.
 */

import { useState } from 'react';
import { Box, Typography, Chip, Collapse, IconButton, LinearProgress, Tooltip, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { Description, ExpandMore, ExpandLess, OpenInNewRounded } from '@mui/icons-material';
import { useNavigate } from 'react-router-dom';
import type { Citation } from '@/types/query';

interface CitationCardProps {
  citation: Citation;
  index: number;
}

function scoreColor(score: number, primaryMain: string, warningMain: string, errorMain: string) {
  if (score >= 0.75) return primaryMain;
  if (score >= 0.5) return warningMain;
  return errorMain;
}

export default function CitationCard({ citation, index }: CitationCardProps) {
  const theme = useTheme();
  const [expanded, setExpanded] = useState(false);
  const isDark = theme.palette.mode === 'dark';
  const navigate = useNavigate();

  const viewSource = (e: React.MouseEvent) => {
    e.stopPropagation();
    navigate(`/documents/${citation.document_id}`);
  };

  const color = scoreColor(
    citation.score,
    theme.palette.primary.main,
    theme.palette.warning.main,
    theme.palette.error.main,
  );
  const pct = Math.round(citation.score * 100);

  return (
    <Box
      sx={{
        border: `1px solid ${alpha(color, 0.3)}`,
        borderRadius: 2,
        overflow: 'hidden',
        bgcolor: isDark ? alpha(color, 0.05) : alpha(color, 0.03),
        transition: 'border-color 0.2s',
        '&:hover': { borderColor: alpha(color, 0.5) },
      }}
    >
      {/* Header row */}
      <Box
        sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 1.5, py: 1, cursor: 'pointer' }}
        onClick={() => setExpanded((v) => !v)}
      >
        {/* Citation number badge */}
        <Box
          sx={{
            width: 20, height: 20, borderRadius: '50%',
            bgcolor: alpha(color, 0.15),
            border: `1px solid ${alpha(color, 0.4)}`,
            display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
          }}
        >
          <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color }}>{index + 1}</Typography>
        </Box>

        <Description sx={{ fontSize: 14, color: theme.palette.text.disabled, flexShrink: 0 }} />

        <Typography
          variant="body2"
          sx={{ flexGrow: 1, fontWeight: 600, fontSize: '0.78rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
        >
          {citation.document_name}
        </Typography>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexShrink: 0 }}>
          {citation.page_number != null && (
            <Chip label={`p.${citation.page_number}`} size="small"
              sx={{ fontSize: '0.62rem', height: 18, '& .MuiChip-label': { px: 0.75 } }} />
          )}
          <Chip
            label={`${pct}%`} size="small"
            sx={{ fontSize: '0.62rem', height: 18, bgcolor: alpha(color, 0.15), color, fontWeight: 700, '& .MuiChip-label': { px: 0.75 } }}
          />
          <Tooltip title="View source in document" arrow>
            <IconButton size="small" sx={{ p: 0.25 }} onClick={viewSource}>
              <OpenInNewRounded sx={{ fontSize: 13 }} />
            </IconButton>
          </Tooltip>
          <IconButton size="small" sx={{ p: 0.25 }}>
            {expanded ? <ExpandLess sx={{ fontSize: 14 }} /> : <ExpandMore sx={{ fontSize: 14 }} />}
          </IconButton>
        </Box>
      </Box>

      {/* Relevance score progress bar */}
      <LinearProgress
        variant="determinate"
        value={pct}
        sx={{ height: 2, bgcolor: alpha(color, 0.1), '& .MuiLinearProgress-bar': { bgcolor: color } }}
      />

      {/* Expanded snippet */}
      <Collapse in={expanded}>
        <Box sx={{ px: 1.5, pb: 1.5, borderTop: `1px solid ${alpha(color, 0.15)}`, pt: 1 }}>
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{
              fontSize: '0.8rem', lineHeight: 1.65, fontStyle: 'italic',
              '&::before': { content: '"\\201C"' },
              '&::after': { content: '"\\201D"' },
            }}
          >
            {citation.text_snippet}
          </Typography>
        </Box>
      </Collapse>
    </Box>
  );
}
