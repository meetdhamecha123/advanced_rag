/**
 * ChatSidebar — session list with create / delete.
 * Extracted from Chat.tsx for reusability and cleanliness.
 */

import {
  Box,
  Button,
  Divider,
  List,
  ListItemButton,
  ListItemText,
  IconButton,
  Typography,
  alpha,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { Add, Delete, Chat as ChatIcon } from '@mui/icons-material';
import { formatDate } from '@/utils/formatters';
import type { ChatSession } from '@/types/chat';

interface ChatSidebarProps {
  sessions: ChatSession[];
  activeChatId: string | null;
  onSelect: (id: string) => void;
  onCreate: () => void;
  onDeleteRequest: (id: string) => void;
  isCreating: boolean;
}

export default function ChatSidebar({
  sessions,
  activeChatId,
  onSelect,
  onCreate,
  onDeleteRequest,
  isCreating,
}: ChatSidebarProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      sx={{
        width: 264,
        flexShrink: 0,
        bgcolor: isDark
          ? alpha(theme.palette.background.paper, 0.5)
          : theme.palette.background.paper,
        borderRadius: 3,
        border: `1px solid ${theme.palette.divider}`,
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
        boxShadow: isDark ? 'none' : `0 4px 20px ${alpha('#000', 0.06)}`,
      }}
    >
      {/* New Chat button */}
      <Box sx={{ p: 1.5 }}>
        <Button
          fullWidth
          variant="contained"
          startIcon={<Add />}
          onClick={onCreate}
          loading={isCreating}
          sx={{ borderRadius: 2, py: 1.2, fontWeight: 700 }}
        >
          New Chat
        </Button>
      </Box>

      <Divider sx={{ borderColor: theme.palette.divider }} />

      <Typography
        variant="caption"
        sx={{
          px: 2,
          pt: 1.5,
          pb: 0.5,
          color: theme.palette.text.disabled,
          fontWeight: 700,
          fontSize: '0.65rem',
          letterSpacing: '0.1em',
          textTransform: 'uppercase',
        }}
      >
        Recent Chats
      </Typography>

      <List sx={{ flexGrow: 1, overflow: 'auto', px: 1, py: 0.5 }}>
        {sessions.map((session) => (
          <ListItemButton
            key={session.id}
            selected={session.id === activeChatId}
            onClick={() => onSelect(session.id)}
            sx={{ borderRadius: 2, mb: 0.25, pr: 0.5, py: 1 }}
          >
            <ListItemText
              primary={session.title}
              secondary={formatDate(session.updated_at)}
              slotProps={{
                primary: {
                  sx: {
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    fontSize: '0.83rem',
                    fontWeight: session.id === activeChatId ? 700 : 500,
                    color:
                      session.id === activeChatId
                        ? theme.palette.text.primary
                        : theme.palette.text.secondary,
                  },
                },
                secondary: { sx: { fontSize: '0.68rem', mt: 0.1 } },
              }}
            />
            <IconButton
              size="small"
              onClick={(e) => {
                e.stopPropagation();
                onDeleteRequest(session.id);
              }}
              sx={{
                opacity: 0.35,
                ml: 0.5,
                flexShrink: 0,
                '&:hover': { opacity: 1, color: theme.palette.error.main },
              }}
            >
              <Delete sx={{ fontSize: 15 }} />
            </IconButton>
          </ListItemButton>
        ))}

        {sessions.length === 0 && (
          <Box sx={{ py: 4, textAlign: 'center' }}>
            <ChatIcon
              sx={{ fontSize: 32, color: theme.palette.text.disabled, mb: 1 }}
            />
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ fontSize: '0.8rem' }}
            >
              No chats yet
            </Typography>
          </Box>
        )}
      </List>
    </Box>
  );
}
