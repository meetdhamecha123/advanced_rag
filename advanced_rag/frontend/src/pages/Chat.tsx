/**
 * Chat Page — full-width RAG chat with session-based messaging.
 *
 * Architecture (Phase 2):
 *   - Chat sessions are managed via the ChatPanel in the side panel
 *   - Document scope is selected via an inline DocumentSelector above the input
 *   - No sidebar clutter — clean chat-focused layout
 *
 * Send flow:
 *   1. Auto-create a session if none is active
 *   2. POST to /chat/sessions/{session_id}/messages (saves to history)
 *   3. On success, invalidate the history query → messages re-fetch & render
 */

import { useState, useCallback, useEffect } from 'react';
import { Box, Typography, Chip, Popover, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import {
  DescriptionOutlined,
  KeyboardArrowDown,
} from '@mui/icons-material';

import { useUIStore } from '@/stores/useUIStore';
import { useCreateSession, SESSIONS_KEY } from '@/hooks/useChatSessions';
import { useChatHistory, historyKey } from '@/hooks/useChatHistory';
import { useDocuments } from '@/hooks/useDocuments';
import { chatApi } from '@/api/chat';

import MessageThread from '@/components/chat/MessageThread';
import ChatInput from '@/components/chat/ChatInput';
import DocumentSelector from '@/components/chat/DocumentSelector';

export default function Chat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  // ── UI State ─────────────────────────────────────────────────────────────────
  const [input, setInput] = useState('');
  const [isSendingMsg, setIsSendingMsg] = useState(false);
  const [docAnchor, setDocAnchor] = useState<HTMLElement | null>(null);

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);
  const selectedDocIds = useUIStore((s) => s.selectedDocIds);
  const setSelectedDocIds = useUIStore((s) => s.setSelectedDocIds);
  const setActivePanel = useUIStore((s) => s.setActivePanel);

  // ── Auto-open Chat panel on mount ──────────────────────────────────────────
  useEffect(() => {
    setActivePanel('chat');
  }, [setActivePanel]);

  // ── Server Data ───────────────────────────────────────────────────────────────
  const { data: historyData } = useChatHistory(activeChatId);
  const { data: docsData } = useDocuments(1, 100, 'indexed');

  const createSession = useCreateSession();

  // ── Send Message Mutation ─────────────────────────────────────────────────────
  const sendMessage = useMutation({
    mutationFn: ({ sessionId, query }: { sessionId: string; query: string }) =>
      chatApi.sendMessage(sessionId, {
        query,
        document_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
        top_k: 10,
        use_cache: true,
      }),
    onSuccess: (_response, { sessionId }) => {
      queryClient.invalidateQueries({ queryKey: historyKey(sessionId) });
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Error: ${err.message}`, { variant: 'error' });
    },
  });

  // ── Handle Send ───────────────────────────────────────────────────────────────
  const handleSend = useCallback(async () => {
    const query = input.trim();
    if (!query || isSendingMsg) return;
    setInput('');
    setIsSendingMsg(true);

    try {
      if (!activeChatId) {
        createSession.mutate(
          {
            title: query.slice(0, 60),
            document_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
          },
          {
            onSuccess: (session) => {
              setActiveChatId(session.id);
              sendMessage.mutate(
                { sessionId: session.id, query },
                { onSettled: () => setIsSendingMsg(false) },
              );
            },
            onError: () => setIsSendingMsg(false),
          },
        );
      } else {
        sendMessage.mutate(
          { sessionId: activeChatId, query },
          { onSettled: () => setIsSendingMsg(false) },
        );
      }
    } catch {
      setIsSendingMsg(false);
    }
  }, [input, isSendingMsg, activeChatId, selectedDocIds, createSession, sendMessage, setActiveChatId]);

  const messages = historyData?.messages ?? [];
  const indexedDocs = docsData?.documents ?? [];

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        height: 'calc(100vh - 56px)',
        borderRadius: '8px',
        border: `1px solid ${theme.palette.divider}`,
        bgcolor: isDark
          ? alpha(theme.palette.background.paper, 0.4)
          : theme.palette.background.paper,
        overflow: 'hidden',
      }}
    >
      {/* ── Document scope strip (click to open selector popover) ──── */}
      <Box
        onClick={(e) => setDocAnchor(e.currentTarget)}
        sx={{
          px: 2, py: 0.65,
          borderBottom: `1px solid ${theme.palette.divider}`,
          bgcolor: isDark ? alpha('#fff', 0.015) : alpha(theme.palette.primary.main, 0.015),
          display: 'flex', alignItems: 'center', gap: 1,
          cursor: 'pointer',
          transition: 'background 0.12s',
          '&:hover': {
            bgcolor: isDark ? alpha('#fff', 0.03) : alpha(theme.palette.primary.main, 0.035),
          },
        }}
      >
        <DescriptionOutlined sx={{ fontSize: 14, color: theme.palette.text.disabled }} />
        <Typography sx={{ fontSize: '0.72rem', color: theme.palette.text.secondary, flex: 1 }}>
          {selectedDocIds.length === 0
            ? 'Searching all documents'
            : `Searching ${selectedDocIds.length} selected document${selectedDocIds.length !== 1 ? 's' : ''}`
          }
        </Typography>
        {selectedDocIds.length > 0 && (
          <Chip
            label={`${selectedDocIds.length}`}
            size="small"
            color="primary"
            sx={{ height: 18, fontSize: '0.62rem', fontWeight: 700, '& .MuiChip-label': { px: 0.75 } }}
          />
        )}
        <KeyboardArrowDown sx={{ fontSize: 16, color: theme.palette.text.disabled }} />
      </Box>

      {/* ── Document selector popover ──── */}
      <Popover
        open={Boolean(docAnchor)}
        anchorEl={docAnchor}
        onClose={() => setDocAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        transformOrigin={{ vertical: 'top', horizontal: 'left' }}
        slotProps={{
          paper: {
            sx: {
              width: 380,
              maxHeight: 420,
              bgcolor: isDark ? '#0D1117' : '#fff',
              border: `1px solid ${theme.palette.divider}`,
              borderRadius: 2,
              boxShadow: isDark
                ? '0 8px 32px rgba(0,0,0,0.6)'
                : '0 8px 32px rgba(0,0,0,0.12)',
            },
          },
        }}
      >
        <DocumentSelector
          documents={indexedDocs}
          selectedIds={selectedDocIds}
          onSelectionChange={setSelectedDocIds}
        />
      </Popover>

      {/* ── Scrollable message area ──────────────────────────────────── */}
      <MessageThread
        messages={messages}
        streamingText=""
        isStreaming={false}
        isSending={isSendingMsg}
        hasSession={!!activeChatId}
      />

      {/* ── Pinned input bar ────────────────────────────────────────── */}
      <ChatInput
        value={input}
        onChange={setInput}
        onSend={handleSend}
        isStreaming={false}
        isSending={isSendingMsg || createSession.isPending}
      />
    </Box>
  );
}
