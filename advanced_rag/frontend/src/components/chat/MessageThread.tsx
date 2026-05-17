/**
 * MessageThread — scrollable list of chat messages.
 * Handles: empty state, history messages, thinking panel, streaming bubble, auto-scroll.
 *
 * NEW: Includes ThinkingPanel above the streaming message to show
 * real-time agent pipeline steps (like Claude's "Thinking..." UI).
 */

import { useEffect, useRef } from 'react';
import { Box, Avatar, alpha, CircularProgress, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { SmartToy } from '@mui/icons-material';
import MessageBubble from './MessageBubble';
import StreamingMessage from './StreamingMessage';
import ThinkingPanel from './ThinkingPanel';
import type { ThinkingStep } from './ThinkingPanel';
import EmptyChat from './EmptyChat';
import type { ChatMessage } from '@/types/chat';

interface MessageThreadProps {
  messages: ChatMessage[];
  streamingText: string;
  isStreaming: boolean;
  /** True while waiting for the backend response (non-streaming) */
  isSending?: boolean;
  hasSession: boolean;
  /** Real-time thinking steps from the agent pipeline */
  thinkingSteps?: ThinkingStep[];
  /** True while agents are still processing (before answer streams) */
  isThinking?: boolean;
}

export default function MessageThread({
  messages,
  streamingText,
  isStreaming,
  isSending = false,
  hasSession,
  thinkingSteps = [],
  isThinking = false,
}: MessageThreadProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const bottomRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom whenever messages change or thinking starts
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streamingText, isStreaming, isSending, thinkingSteps.length]);

  // Show welcome empty state only when no session is active AND no messages
  const showEmpty = !hasSession && messages.length === 0;

  return (
    <Box sx={{ flexGrow: 1, overflow: 'auto', px: 3, py: 3 }}>
      {showEmpty ? (
        <EmptyChat />
      ) : (
        <>
          {/* Render all historical messages */}
          {messages.map((msg) => (
            <MessageBubble
              key={msg.id}
              message={msg}
            />
          ))}

          {/* Live streaming bubble with thinking panel (SSE) */}
          {(isStreaming || isThinking) && (
            <Box sx={{ display: 'flex', gap: 1.5, mb: 3, alignItems: 'flex-start' }}>
              <Avatar
                sx={{
                  width: 34,
                  height: 34,
                  flexShrink: 0,
                  bgcolor: isDark
                    ? alpha(theme.palette.secondary.main, 0.2)
                    : alpha(theme.palette.secondary.main, 0.12),
                }}
              >
                <SmartToy sx={{ fontSize: 18, color: theme.palette.secondary.main }} />
              </Avatar>
              <Box
                sx={{
                  maxWidth: '72%',
                  p: 2,
                  borderRadius: '4px 16px 16px 16px',
                  bgcolor: isDark
                    ? alpha('#fff', 0.04)
                    : alpha(theme.palette.primary.main, 0.02),
                  border: `1px solid ${theme.palette.divider}`,
                }}
              >
                {/* Thinking panel — shows agent steps */}
                {thinkingSteps.length > 0 && (
                  <ThinkingPanel
                    steps={thinkingSteps}
                    isActive={isThinking}
                  />
                )}

                {/* Streaming text or thinking dots */}
                {streamingText ? (
                  <StreamingMessage text={streamingText} />
                ) : isThinking ? (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <CircularProgress size={14} />
                    <Typography variant="body2" color="text.secondary" sx={{ fontSize: '0.85rem' }}>
                      Agents working…
                    </Typography>
                  </Box>
                ) : null}
              </Box>
            </Box>
          )}

          {/* "Thinking" indicator for non-streaming sends (fallback) */}
          {isSending && !isStreaming && !isThinking && (
            <Box sx={{ display: 'flex', gap: 1.5, mb: 3, alignItems: 'flex-start' }}>
              <Avatar
                sx={{
                  width: 34,
                  height: 34,
                  flexShrink: 0,
                  bgcolor: isDark
                    ? alpha(theme.palette.secondary.main, 0.2)
                    : alpha(theme.palette.secondary.main, 0.12),
                }}
              >
                <SmartToy sx={{ fontSize: 18, color: theme.palette.secondary.main }} />
              </Avatar>
              <Box
                sx={{
                  maxWidth: '72%',
                  p: 2,
                  borderRadius: '4px 16px 16px 16px',
                  bgcolor: isDark
                    ? alpha('#fff', 0.04)
                    : alpha(theme.palette.primary.main, 0.02),
                  border: `1px solid ${theme.palette.divider}`,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                  <CircularProgress size={16} thickness={4} />
                  <Box>
                    <Typography variant="body2" sx={{ fontSize: '0.85rem', fontWeight: 600 }}>
                      Searching documents & generating answer…
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.72rem' }}>
                      This may take a few seconds
                    </Typography>
                  </Box>
                </Box>
              </Box>
            </Box>
          )}

          {/* Empty session selected but no messages yet (not sending) */}
          {hasSession && messages.length === 0 && !isSending && !isStreaming && !isThinking && (
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', opacity: 0.5 }}>
              <Typography variant="body2" color="text.secondary">
                Send a message to start the conversation
              </Typography>
            </Box>
          )}
        </>
      )}

      <div ref={bottomRef} />
    </Box>
  );
}
