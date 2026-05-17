/**
 * ChatPanel — side panel content when Chat icon is active.
 * Shows: New Chat button + recent session list.
 */

import { Box, Typography, Button, IconButton, Tooltip, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Add,
  Close as CloseIcon,
  ChatBubbleOutlineRounded as ChatBubbleIcon,
} from '@mui/icons-material';
import { useNavigate, useLocation } from 'react-router-dom';
import { useUIStore } from '@/stores/useUIStore';
import { useChatSessions, useCreateSession, useDeleteSession } from '@/hooks/useChatSessions';
import { formatDate } from '@/utils/formatters';

export default function ChatPanel() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const navigate = useNavigate();
  const location = useLocation();

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  const { data: sessionsData } = useChatSessions();
  const createSession = useCreateSession();
  const deleteSession = useDeleteSession();

  const sessions = sessionsData?.sessions ?? [];

  const handleNewChat = () => {
    createSession.mutate({ title: 'New Chat' }, {
      onSuccess: (session) => {
        setActiveChatId(session.id);
        if (!location.pathname.startsWith('/chat')) navigate('/chat');
      },
    });
  };

  const handleSelectChat = (id: string) => {
    setActiveChatId(id);
    if (!location.pathname.startsWith('/chat')) navigate('/chat');
  };

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Header */}
      <Box sx={{ px: 1.5, pt: 1.5, pb: 1 }}>
        <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: theme.palette.text.disabled, mb: 1 }}>
          Chat Sessions
        </Typography>
        <Button
          fullWidth variant="contained" size="small"
          startIcon={<Add sx={{ fontSize: 14 }} />}
          onClick={handleNewChat}
          disabled={createSession.isPending}
          sx={{
            borderRadius: '6px', py: 0.6, fontSize: '0.72rem', fontWeight: 600,
            boxShadow: 'none',
            '&:hover': { boxShadow: `0 4px 14px ${alpha(theme.palette.primary.main, 0.35)}` },
          }}
        >
          {createSession.isPending ? 'Creating…' : 'New Chat'}
        </Button>
      </Box>

      {/* Session list */}
      <Box sx={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', px: 0.5, pb: 1 }}>
        {sessions.length === 0 ? (
          <Box sx={{ py: 4, textAlign: 'center' }}>
            <ChatBubbleIcon sx={{ fontSize: 28, color: theme.palette.text.disabled, mb: 1 }} />
            <Typography sx={{ fontSize: '0.72rem', color: theme.palette.text.disabled }}>
              No chats yet
            </Typography>
          </Box>
        ) : (
          sessions.map((session) => {
            const isActive = session.id === activeChatId && location.pathname.startsWith('/chat');
            return (
              <Box
                key={session.id}
                onClick={() => handleSelectChat(session.id)}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 1,
                  px: 1.25, py: 0.6, mx: 0.5, mb: 0.25,
                  borderRadius: '6px', cursor: 'pointer',
                  bgcolor: isActive
                    ? alpha(theme.palette.primary.main, isDark ? 0.12 : 0.07)
                    : 'transparent',
                  borderLeft: isActive
                    ? `2px solid ${theme.palette.primary.main}`
                    : '2px solid transparent',
                  transition: 'all 0.12s',
                  '&:hover': {
                    bgcolor: isActive
                      ? alpha(theme.palette.primary.main, isDark ? 0.16 : 0.10)
                      : isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
                  },
                  '&:hover .delete-btn': { opacity: 0.5 },
                }}
              >
                <ChatBubbleIcon sx={{ fontSize: 12, color: isActive ? theme.palette.primary.main : theme.palette.text.disabled, flexShrink: 0 }} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography sx={{
                    fontSize: '0.72rem', fontWeight: isActive ? 600 : 400,
                    color: isActive ? theme.palette.text.primary : theme.palette.text.secondary,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    lineHeight: 1.3,
                  }}>
                    {session.title}
                  </Typography>
                  <Typography sx={{ fontSize: '0.6rem', color: theme.palette.text.disabled, lineHeight: 1 }}>
                    {formatDate(session.updated_at)}
                  </Typography>
                </Box>
                <IconButton
                  className="delete-btn" size="small"
                  onClick={(e) => { e.stopPropagation(); if (confirm('Delete this chat?')) deleteSession.mutate(session.id); }}
                  sx={{ opacity: 0, p: 0.25, flexShrink: 0, transition: 'opacity 0.15s', color: theme.palette.text.disabled, '&:hover': { opacity: 1, color: theme.palette.error.main } }}
                >
                  <CloseIcon sx={{ fontSize: 12 }} />
                </IconButton>
              </Box>
            );
          })
        )}
      </Box>
    </Box>
  );
}
