/**
 * Chat Page — full-width RAG chat using the session-based message endpoint.
 *
 * Multi-document support:
 *   - Users select multiple documents via checkboxes (DocumentSelector)
 *   - Selected document_ids are sent with each message
 *   - Retrieval is filtered to only selected documents
 *
 * Send flow:
 *   1. Auto-create a session if none is active
 *   2. POST to /chat/sessions/{session_id}/messages (saves to history)
 *   3. On success, invalidate the history query → messages re-fetch & render
 */

import { useState, useCallback } from 'react';
import { Box, alpha, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { useQueryClient, useMutation } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';

import { useUIStore } from '@/stores/useUIStore';
import { useCreateSession, SESSIONS_KEY } from '@/hooks/useChatSessions';
import { useChatHistory, historyKey } from '@/hooks/useChatHistory';
import { useDocuments } from '@/hooks/useDocuments';
import { chatApi } from '@/api/chat';

import MessageThread from '@/components/chat/MessageThread';
import ChatInput from '@/components/chat/ChatInput';

export default function Chat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  // ── UI State ─────────────────────────────────────────────────────────────────
  const [input, setInput] = useState('');
  const [isSendingMsg, setIsSendingMsg] = useState(false);

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);
  const selectedDocIds = useUIStore((s) => s.selectedDocIds);

  // ── Server Data ───────────────────────────────────────────────────────────────
  const { data: historyData } = useChatHistory(activeChatId);
  const { data: docsData } = useDocuments(1, 100, 'indexed');

  const createSession = useCreateSession();

  // ── Send Message Mutation ─────────────────────────────────────────────────────
  // Uses the dedicated session-chat endpoint which saves messages to DB history
  const sendMessage = useMutation({
    mutationFn: ({ sessionId, query }: { sessionId: string; query: string }) =>
      chatApi.sendMessage(sessionId, {
        query,
        document_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
        top_k: 10,
        use_cache: true,
      }),
    onSuccess: (_response, { sessionId }) => {
      // Invalidate history so the new user + assistant messages appear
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
        // Auto-create session first, then send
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
        height: 'calc(100vh - 68px)',
        borderRadius: '8px',
        border: `1px solid ${theme.palette.divider}`,
        bgcolor: isDark
          ? alpha(theme.palette.background.paper, 0.4)
          : theme.palette.background.paper,
        overflow: 'hidden',
      }}
    >
      {/* Selected context strip */}
      {selectedDocIds.length > 0 && (
        <Box
          sx={{
            px: 2, py: 0.5,
            borderBottom: `1px solid ${theme.palette.divider}`,
            bgcolor: isDark ? alpha(theme.palette.primary.main, 0.06) : alpha(theme.palette.primary.main, 0.03),
            display: 'flex', alignItems: 'center', gap: 1,
          }}
        >
          <Box sx={{ width: 6, height: 6, borderRadius: '50%', bgcolor: theme.palette.primary.main, flexShrink: 0 }} />
          <Typography sx={{ fontSize: '0.68rem', color: theme.palette.primary.main, fontWeight: 500 }}>
            Searching across {selectedDocIds.length} selected document{selectedDocIds.length !== 1 ? 's' : ''}
          </Typography>
        </Box>
      )}
      {/* ── Scrollable message area ───────────────────────────────────── */}
      <MessageThread
        messages={messages}
        streamingText=""
        isStreaming={false}
        isSending={isSendingMsg}
        hasSession={!!activeChatId}
      />

      {/* ── Pinned input bar ───────────────────── */}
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
