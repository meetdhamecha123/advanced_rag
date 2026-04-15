/**
 * EmptyChat — welcoming empty state shown when no session is active.
 * Suggests what the user can do next.
 */

import { Box, Typography, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { SmartToy, Upload, QuestionAnswer } from '@mui/icons-material';

const steps = [
  { icon: <Upload />, label: 'Upload a document in the Document Library' },
  { icon: <QuestionAnswer />, label: 'Click "New Chat" and ask a question' },
  { icon: <SmartToy />, label: 'The AI answers from your document content' },
];

export default function EmptyChat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100%',
        gap: 3,
        px: 4,
      }}
    >
      {/* Animated icon orb */}
      <Box
        sx={{
          width: 88,
          height: 88,
          borderRadius: '50%',
          background: `linear-gradient(135deg, ${alpha(theme.palette.primary.main, 0.2)}, ${alpha(theme.palette.secondary.main, 0.15)})`,
          border: `2px solid ${alpha(theme.palette.primary.main, 0.25)}`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: `0 0 40px ${alpha(theme.palette.primary.main, isDark ? 0.2 : 0.12)}`,
          animation: 'pulse 3s ease-in-out infinite',
          '@keyframes pulse': {
            '0%, 100%': { boxShadow: `0 0 40px ${alpha(theme.palette.primary.main, 0.15)}` },
            '50%': { boxShadow: `0 0 60px ${alpha(theme.palette.primary.main, 0.35)}` },
          },
        }}
      >
        <SmartToy sx={{ fontSize: 42, color: theme.palette.primary.main }} />
      </Box>

      <Box sx={{ textAlign: 'center' }}>
        <Typography variant="h5" sx={{ fontWeight: 800, mb: 1 }}>
          Ask anything about your documents
        </Typography>
        <Typography color="text.secondary" sx={{ maxWidth: 420, lineHeight: 1.7, fontSize: '0.95rem' }}>
          I answer strictly from your uploaded documents — no hallucinations,
          with source citations for every answer.
        </Typography>
      </Box>

      {/* How-to steps */}
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5, mt: 1, width: '100%', maxWidth: 360 }}>
        {steps.map((step, i) => (
          <Box
            key={i}
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 2,
              p: 1.5,
              borderRadius: 2,
              bgcolor: isDark ? alpha('#fff', 0.03) : alpha(theme.palette.primary.main, 0.03),
              border: `1px solid ${theme.palette.divider}`,
            }}
          >
            <Box
              sx={{
                width: 32,
                height: 32,
                borderRadius: '50%',
                bgcolor: alpha(theme.palette.primary.main, 0.1),
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
                color: theme.palette.primary.main,
                '& svg': { fontSize: 16 },
              }}
            >
              {step.icon}
            </Box>
            <Typography variant="body2" color="text.secondary" sx={{ fontSize: '0.84rem' }}>
              {step.label}
            </Typography>
          </Box>
        ))}
      </Box>
    </Box>
  );
}
