/**
 * StreamingMessage — animated typing indicator while SSE tokens arrive.
 * Shows accumulated text with a blinking cursor.
 */

import { Box, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import MarkdownRenderer from '@/components/common/MarkdownRenderer';

interface StreamingMessageProps {
  text: string;
}

export default function StreamingMessage({ text }: StreamingMessageProps) {
  const theme = useTheme();

  return (
    <Box sx={{ position: 'relative' }}>
      {text ? (
        <Box sx={{ position: 'relative', display: 'inline' }}>
          <MarkdownRenderer content={text} />
          {/* Blinking cursor appended after content */}
          <Box
            component="span"
            sx={{
              display: 'inline-block',
              width: 2,
              height: '1.1em',
              bgcolor: theme.palette.primary.main,
              ml: 0.5,
              verticalAlign: 'text-bottom',
              borderRadius: 1,
              animation: 'blink 1s step-end infinite',
              '@keyframes blink': {
                '0%, 100%': { opacity: 1 },
                '50%': { opacity: 0 },
              },
            }}
          />
        </Box>
      ) : (
        // Typing dots indicator when no text yet
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6, py: 0.5 }}>
          {[0, 1, 2].map((i) => (
            <Box
              key={i}
              sx={{
                width: 8,
                height: 8,
                borderRadius: '50%',
                bgcolor: alpha(theme.palette.primary.main, 0.7),
                animation: 'bounce 1.2s ease-in-out infinite',
                animationDelay: `${i * 0.2}s`,
                '@keyframes bounce': {
                  '0%, 80%, 100%': { transform: 'scale(0.7)', opacity: 0.4 },
                  '40%': { transform: 'scale(1)', opacity: 1 },
                },
              }}
            />
          ))}
        </Box>
      )}
    </Box>
  );
}
