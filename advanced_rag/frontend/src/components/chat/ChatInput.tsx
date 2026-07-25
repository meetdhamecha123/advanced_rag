/**
 * ChatInput — message input bar with document selector and send button.
 * Supports: Enter to send, Shift+Enter for newline, disabled during streaming.
 * Now uses multi-document selection via DocumentSelector component.
 */

import {
  Box,
  TextField,
  IconButton,
  alpha,
  Tooltip,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { Send, Stop } from '@mui/icons-material';

interface ChatInputProps {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop?: () => void;
  isStreaming: boolean;
  isSending: boolean;
}

export default function ChatInput({
  value,
  onChange,
  onSend,
  onStop,
  isStreaming,
  isSending,
}: ChatInputProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isDisabled = (!value.trim() && !isStreaming) || isSending;

  return (
    <Box
      sx={{
        p: 2,
        flexShrink: 0, // Never compress — always visible at bottom
        borderTop: `1px solid ${theme.palette.divider}`,
        bgcolor: isDark
          ? alpha('#fff', 0.02)
          : alpha(theme.palette.primary.main, 0.01),
      }}
    >
      {/* ── Input row ─────────────────────────────────────────────── */}
      <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'flex-end' }}>
        {/* Text input */}
        <TextField
          fullWidth
          placeholder={
            isStreaming || isSending
              ? 'AI is responding…'
              : 'Ask anything about your documents…'
          }
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              if (!isStreaming && !isSending && value.trim()) onSend();
            }
          }}
          multiline
          minRows={2}
          maxRows={6}
          disabled={isStreaming || isSending}
          sx={{
            '& .MuiOutlinedInput-root': {
              borderRadius: 3,
              fontSize: '1rem',
              lineHeight: 1.5,
              padding: '12px 16px',
              bgcolor: isDark ? alpha(theme.palette.background.paper, 0.8) : '#ffffff',
              transition: 'all 0.2s cubic-bezier(0.4, 0, 0.2, 1)',
              '& fieldset': {
                borderColor: isDark ? alpha('#fff', 0.12) : alpha('#000', 0.12),
                borderWidth: '1.5px',
              },
              '&:hover fieldset': {
                borderColor: alpha(theme.palette.primary.main, 0.45),
              },
              '&.Mui-focused fieldset': {
                borderColor: theme.palette.primary.main,
                borderWidth: '1.5px',
              },
              '&.Mui-focused': {
                boxShadow: `0 0 0 4px ${alpha(theme.palette.primary.main, 0.14)}, 0 4px 20px ${alpha(theme.palette.primary.main, 0.08)}`,
              },
            },
          }}
        />

        {/* Send / Stop button */}
        {isStreaming ? (
          <Tooltip title="Stop generating">
            <IconButton
              onClick={onStop}
              sx={{
                width: 46,
                height: 46,
                flexShrink: 0,
                borderRadius: 3,
                bgcolor: alpha(theme.palette.error.main, 0.12),
                color: theme.palette.error.main,
                border: `1.5px solid ${alpha(theme.palette.error.main, 0.3)}`,
                '&:hover': {
                  bgcolor: alpha(theme.palette.error.main, 0.2),
                  transform: 'scale(1.04)',
                },
                transition: 'all 0.2s',
              }}
            >
              <Stop />
            </IconButton>
          </Tooltip>
        ) : (
          <Tooltip title="Send (Enter)">
            <span>
              <IconButton
                onClick={onSend}
                disabled={isDisabled}
                sx={{
                  width: 46,
                  height: 46,
                  flexShrink: 0,
                  borderRadius: 3,
                  background: theme.palette.primary.main,
                  color: '#fff',
                  '&:hover': {
                    background: theme.palette.primary.dark,
                    transform: 'scale(1.05)',
                  },
                  '&.Mui-disabled': {
                    background: theme.palette.action.disabledBackground,
                    color: theme.palette.action.disabled,
                  },
                  boxShadow: `0 4px 14px ${alpha(theme.palette.primary.main, 0.4)}`,
                  transition: 'all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1)',
                }}
              >
                <Send fontSize="small" />
              </IconButton>
            </span>
          </Tooltip>
        )}
      </Box>
    </Box>
  );
}
