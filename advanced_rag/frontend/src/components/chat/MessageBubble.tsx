/**
 * MessageBubble — renders a single chat message (user or assistant).
 * - User: right-aligned, primary accent
 * - Assistant: left-aligned, with markdown, performance badges, confidence score,
 *              collapsed thinking steps, and follow-up suggestions
 */

import { Box, Avatar, Typography, Chip, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { Person, SmartToy, Bolt, Psychology, Cached } from '@mui/icons-material';
import MarkdownRenderer from '@/components/common/MarkdownRenderer';
import ConfidenceBadge from '@/components/common/ConfidenceBadge';
import ThinkingPanel from './ThinkingPanel';
import FollowUpSuggestions from './FollowUpSuggestions';
import { formatDuration } from '@/utils/formatters';
import type { ChatMessage } from '@/types/chat';

interface MessageBubbleProps {
  message: ChatMessage;
  onFollowUpSelect?: (text: string) => void;
}

export default function MessageBubble({ message, onFollowUpSelect }: MessageBubbleProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isUser = message.role === 'user';

  return (
    <Box
      sx={{
        display: 'flex',
        gap: 1.5,
        mb: 3,
        flexDirection: isUser ? 'row-reverse' : 'row',
        alignItems: 'flex-start',
      }}
    >
      {/* Avatar */}
      <Avatar
        sx={{
          width: 34,
          height: 34,
          flexShrink: 0,
          bgcolor: isUser
            ? theme.palette.primary.main
            : isDark
            ? alpha(theme.palette.secondary.main, 0.2)
            : alpha(theme.palette.secondary.main, 0.12),
          boxShadow: isUser
            ? `0 4px 12px ${alpha(theme.palette.primary.main, 0.35)}`
            : 'none',
        }}
      >
        {isUser ? (
          <Person sx={{ fontSize: 18 }} />
        ) : (
          <SmartToy sx={{ fontSize: 18, color: theme.palette.secondary.main }} />
        )}
      </Avatar>

      {/* Content bubble */}
      <Box sx={{ maxWidth: '72%' }}>
        <Box
          sx={{
            p: 2,
            borderRadius: isUser ? '16px 4px 16px 16px' : '4px 16px 16px 16px',
            bgcolor: isUser
              ? alpha(theme.palette.primary.main, isDark ? 0.18 : 0.1)
              : isDark
              ? alpha('#fff', 0.04)
              : alpha(theme.palette.primary.main, 0.02),
            border: `1px solid ${
              isUser
                ? alpha(theme.palette.primary.main, 0.25)
                : theme.palette.divider
            }`,
          }}
        >
          {/* Thinking steps (collapsed for past messages) */}
          {!isUser && message.thinking_steps && message.thinking_steps.length > 0 && (
            <ThinkingPanel
              steps={message.thinking_steps}
              isActive={false}
              defaultExpanded={false}
            />
          )}

          {/* Message text */}
          {isUser ? (
            <Typography
              variant="body2"
              sx={{ lineHeight: 1.7, color: theme.palette.text.primary }}
            >
              {message.content}
            </Typography>
          ) : (
            <MarkdownRenderer content={message.content} />
          )}

          {/* Performance badges (assistant only) */}
          {!isUser && (
            <Box sx={{ display: 'flex', gap: 0.75, mt: 1.5, flexWrap: 'wrap', alignItems: 'center' }}>
              {message.retrieval_time_ms != null && (
                <Chip
                  icon={<Bolt sx={{ fontSize: 12 }} />}
                  label={`${formatDuration(message.retrieval_time_ms)} retrieve`}
                  size="small"
                  variant="outlined"
                  sx={{ fontSize: '0.65rem', height: 20, '& .MuiChip-label': { px: 0.75 } }}
                />
              )}
              {message.generation_time_ms != null && (
                <Chip
                  icon={<Psychology sx={{ fontSize: 12 }} />}
                  label={`${formatDuration(message.generation_time_ms)} generate`}
                  size="small"
                  variant="outlined"
                  sx={{ fontSize: '0.65rem', height: 20, '& .MuiChip-label': { px: 0.75 } }}
                />
              )}
              {message.from_cache === 1 && (
                <Chip
                  icon={<Cached sx={{ fontSize: 12 }} />}
                  label="Cache hit"
                  size="small"
                  color="success"
                  variant="outlined"
                  sx={{ fontSize: '0.65rem', height: 20, '& .MuiChip-label': { px: 0.75 } }}
                />
              )}
              {/* Confidence badge — shown when backend provides score */}
              {message.confidence_score != null &&
                message.confidence_level != null &&
                message.hallucination_risk != null && (
                  <ConfidenceBadge
                    score={message.confidence_score}
                    level={message.confidence_level}
                    hallucination_risk={message.hallucination_risk}
                    reason={message.confidence_reason}
                    compact
                  />
                )}
            </Box>
          )}

          {/* Follow-up suggestions */}
          {!isUser && message.follow_up_suggestions && onFollowUpSelect && (
            <FollowUpSuggestions
              suggestions={message.follow_up_suggestions}
              onSelect={onFollowUpSelect}
            />
          )}
        </Box>
      </Box>
    </Box>
  );
}
