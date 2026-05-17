/**
 * FollowUpSuggestions — clickable follow-up question pills shown
 * after an AI response. Clicking a suggestion auto-fills the chat input.
 */

import { Box, Chip, alpha, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { AutoAwesome } from '@mui/icons-material';

interface FollowUpSuggestionsProps {
  suggestions: string[];
  onSelect: (suggestion: string) => void;
}

export default function FollowUpSuggestions({
  suggestions,
  onSelect,
}: FollowUpSuggestionsProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  if (!suggestions || suggestions.length === 0) return null;

  return (
    <Box
      sx={{
        mt: 1.5,
        pt: 1.5,
        borderTop: `1px solid ${alpha(theme.palette.divider, 0.5)}`,
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 0.8 }}>
        <AutoAwesome
          sx={{
            fontSize: 12,
            color: theme.palette.primary.main,
            opacity: 0.7,
          }}
        />
        <Typography
          variant="caption"
          sx={{
            fontSize: '0.62rem',
            fontWeight: 600,
            color: alpha(theme.palette.text.secondary, 0.6),
            letterSpacing: '0.04em',
            textTransform: 'uppercase',
          }}
        >
          Follow-up questions
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
        {suggestions.slice(0, 4).map((suggestion, i) => (
          <Chip
            key={i}
            label={suggestion}
            size="small"
            variant="outlined"
            onClick={() => onSelect(suggestion)}
            sx={{
              fontSize: '0.68rem',
              height: 26,
              maxWidth: '100%',
              cursor: 'pointer',
              borderColor: alpha(theme.palette.primary.main, 0.2),
              color: theme.palette.text.secondary,
              bgcolor: alpha(theme.palette.primary.main, isDark ? 0.05 : 0.02),
              transition: 'all 0.2s ease',
              '& .MuiChip-label': {
                px: 1,
                whiteSpace: 'normal',
                lineHeight: 1.3,
              },
              '&:hover': {
                bgcolor: alpha(theme.palette.primary.main, 0.1),
                borderColor: theme.palette.primary.main,
                color: theme.palette.primary.main,
                transform: 'translateY(-1px)',
                boxShadow: `0 2px 8px ${alpha(theme.palette.primary.main, 0.15)}`,
              },
              animation: 'fadeIn 0.3s ease-out',
              animationDelay: `${i * 80}ms`,
              animationFillMode: 'both',
              '@keyframes fadeIn': {
                from: { opacity: 0, transform: 'translateY(4px)' },
                to: { opacity: 1, transform: 'translateY(0)' },
              },
            }}
          />
        ))}
      </Box>
    </Box>
  );
}
