/**
 * WorkspaceChat — right-panel AI chat with context-awareness and inline citations.
 *
 * Features:
 *  - Context header (active document + selected docs + selected text)
 *  - Quick actions (Summarize, Extract, Q&A)
 *  - Inline citations: [1], [2] in AI responses become clickable chips
 *  - Message thread with timing badges
 */

import { useState, useCallback, useEffect, useRef, useMemo } from 'react';
import {
  Box, Typography, Chip, IconButton, Tooltip,
  alpha, Popover, Menu, MenuItem,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  SmartToyRounded,
  PersonRounded,
  AutoAwesomeRounded,
  SummarizeRounded,
  ListAltRounded,
  QuizRounded,
  TranslateRounded,
  DescriptionOutlined,
  PushPin,
  Send,
  Close,
  FormatQuote,
  KeyboardArrowDownRounded,
  StopRounded,
} from '@mui/icons-material';
import { useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';

import { useWorkspaceStore } from '@/stores/useWorkspaceStore';
import { useUIStore } from '@/stores/useUIStore';
import { useChatHistory, historyKey } from '@/hooks/useChatHistory';
import { useCreateSession, SESSIONS_KEY } from '@/hooks/useChatSessions';
import { chatApi } from '@/api/chat';
import type { ModelMode } from '@/types/chat';
import DebugPanel from '@/components/workspace/DebugPanel';
import ThinkingPanel from '@/components/chat/ThinkingPanel';
import FollowUpSuggestions from '@/components/chat/FollowUpSuggestions';
import type { ChatMessage } from '@/types/chat';
import type { Citation } from '@/types/query';

/* ── Quick Action Buttons ────────────────────────────────────────────────── */
const QUICK_ACTIONS = [
  { label: 'Summarize', icon: SummarizeRounded, prompt: 'Summarize this document concisely.' },
  { label: 'Key Info', icon: ListAltRounded, prompt: 'Extract the key information and important details from this document.' },
  { label: 'Q&A', icon: QuizRounded, prompt: 'Generate 5 important questions and answers about this document.' },
  { label: 'Translate', icon: TranslateRounded, prompt: 'Translate the key content of this document to English. If it is already in English, translate it to Hindi.' },
];

/* ── Citation parsing ─────────────────────────────────────────────────────── */
type ContentPart = { type: 'text'; text: string } | { type: 'citation'; index: number };

function parseContentWithCitations(text: string): ContentPart[] {
  const parts: ContentPart[] = [];
  // Match [1], [2], [Source 1], etc.
  const regex = /\[(?:Source\s*)?(\d+)\]/g;
  let lastIndex = 0;
  let match;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: 'text', text: text.slice(lastIndex, match.index) });
    }
    parts.push({ type: 'citation', index: parseInt(match[1], 10) });
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < text.length) {
    parts.push({ type: 'text', text: text.slice(lastIndex) });
  }

  return parts;
}

export default function WorkspaceChat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // ── State ─────────────────────────────────────────────────────────────
  const [input, setInput] = useState('');
  const [debugOpen, setDebugOpen] = useState(false);
  const [lastResponse, setLastResponse] = useState<{
    retrievalTimeMs?: number | null;
    generationTimeMs?: number | null;
    totalTimeMs?: number | null;
    confidenceScore?: number | null;
    confidenceLevel?: string | null;
    hallucinationRisk?: string | null;
  }>({});

  const activeDocument = useWorkspaceStore((s) => s.activeDocument);
  const selectedDocIds = useWorkspaceStore((s) => s.selectedDocIds);
  const selectedText = useWorkspaceStore((s) => s.selectedText);
  const setSelectedText = useWorkspaceStore((s) => s.setSelectedText);
  const latestCitations = useWorkspaceStore((s) => s.latestCitations);
  const setLatestCitations = useWorkspaceStore((s) => s.setLatestCitations);

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  const createSession = useCreateSession();

  // ── Chat History ──────────────────────────────────────────────────────
  const { data: historyData } = useChatHistory(activeChatId);
  const messages = historyData?.messages ?? [];


  // Auto-scroll is handled below (after border/bg declarations)

  // ── Build the effective doc IDs for queries ───────────────────────────
  const getEffectiveDocIds = useCallback((): string[] | undefined => {
    // Priority: explicit multi-select > active document > all
    if (selectedDocIds.length > 0) return selectedDocIds;
    if (activeDocument) return [activeDocument.id];
    return undefined;
  }, [selectedDocIds, activeDocument]);

  // ── CRITICAL FIX: Reset chat session when document context changes ──
  // Without this, activeChatId persists from a previous document,
  // so queries go to a stale session scoped to wrong document_ids.
  // This is the root cause of "I couldn't find relevant information"
  // when asking about a selected document.
  const docContextKey = useMemo(() => {
    // NOTE: copy before sorting. Array.sort() mutates in place, and selectedDocIds
    // is live Zustand store state — sorting it here reordered the store during
    // render, which could flip this key between renders and fire the reset effect
    // below mid-conversation, nulling activeChatId and dropping the message.
    if (selectedDocIds.length > 0) return `sel:${[...selectedDocIds].sort().join(',')}`;
    if (activeDocument) return `doc:${activeDocument.id}`;
    return 'all';
  }, [selectedDocIds, activeDocument]);

  const prevDocContextRef = useRef(docContextKey);

  useEffect(() => {
    if (prevDocContextRef.current !== docContextKey) {
      prevDocContextRef.current = docContextKey;
      // Reset to fresh chat for the new document context
      setActiveChatId(null);
      setLiveThinkingSteps([]);
      setLiveAnswer('');
      setPendingQuery(null);
      setLastResponse({});
      setLatestCitations([]);
    }
  }, [docContextKey, setActiveChatId, setLatestCitations]);

  // ── Track the pending query for optimistic display ──────────────────
  const [pendingQuery, setPendingQuery] = useState<string | null>(null);

  // ── Model tier for this chat (mirrors the Agent's picker) ──────────
  // 'auto' asks the backend's ModelRouter to classify the question and pick the
  // cheapest tier that can answer it; naming a tier pins it for every generative
  // stage of the turn.
  const [modelMode, setModelMode] = useState<ModelMode>('auto');
  const [modelAnchor, setModelAnchor] = useState<null | HTMLElement>(null);
  const MODEL_OPTS: { value: ModelMode; label: string; hint: string }[] = [
    { value: 'auto', label: '⚡ Auto', hint: 'A classifier picks the tier per question' },
    { value: 'opus', label: '🧠 Opus', hint: 'Deep reasoning, slower' },
    { value: 'sonnet', label: '🎯 Sonnet', hint: 'Near-Opus quality, cheaper' },
    { value: 'haiku', label: '🍃 Haiku', hint: 'Fast, lighter' },
  ];
  const modelLabel = MODEL_OPTS.find((o) => o.value === modelMode)?.label ?? '⚡ Auto';

  // ── Live SSE streaming state ───────────────────────────────────────
  const [liveThinkingSteps, setLiveThinkingSteps] = useState<Array<{
    agent: string; step: string; icon: string; elapsed_ms?: number;
    provider?: string; model?: string;
  }>>([]);
  const [liveAnswer, setLiveAnswer] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);

  // Lets the user abort a long answer mid-stream. Without it a slow question holds
  // the composer hostage until the backend finishes.
  const abortRef = useRef<AbortController | null>(null);

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  // ── Send Message (SSE Streaming) ──────────────────────────────────
  const handleStreamSend = useCallback(async (sessionId: string, query: string) => {
    setIsStreaming(true);
    setLiveThinkingSteps([]);
    setLiveAnswer('');

    const controller = new AbortController();
    abortRef.current = controller;
    let aborted = false;

    try {
      const response = await chatApi.sendMessageStream(sessionId, {
        query,
        document_ids: getEffectiveDocIds(),
        top_k: 10,
        use_reasoning: true,
        model_mode: modelMode,
      }, controller.signal);

      if (!response.ok || !response.body) {
        throw new Error(`Stream failed: ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; // keep incomplete line in buffer

        let currentEvent = '';
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEvent = line.slice(7).trim();
          } else if (line.startsWith('data: ')) {
            const jsonStr = line.slice(6);
            try {
              const data = JSON.parse(jsonStr);

              if (currentEvent === 'thinking') {
                // Live thinking step arrived!
                setLiveThinkingSteps(prev => [...prev, data]);
              } else if (currentEvent === 'done') {
                // Final metadata
                if (data.citations?.length) {
                  setLatestCitations(data.citations);
                }
                setLastResponse({
                  retrievalTimeMs: data.retrieval_time_ms,
                  generationTimeMs: data.total_time_ms,
                  totalTimeMs: data.total_time_ms,
                  confidenceScore: data.confidence_score,
                  confidenceLevel: data.confidence_level,
                  hallucinationRisk: data.hallucination_risk,
                });
              } else if (currentEvent === 'error') {
                enqueueSnackbar(`Error: ${data.error}`, { variant: 'error' });
              } else {
                // Default data event = text chunk
                if (data.text) {
                  setLiveAnswer(prev => prev + data.text);
                }
              }
              currentEvent = ''; // reset after processing data
            } catch {
              // Ignore parse errors
            }
          } else if (line === '') {
            currentEvent = ''; // reset on empty line
          }
        }
      }
    } catch (err: unknown) {
      // A user-initiated abort is not an error, so no red toast. It IS, however, a
      // point where the server never finished: aborting the fetch cancels the SSE
      // generator before it writes the assistant message, so nothing was persisted.
      // Flag it so `finally` keeps the partial text on screen instead of refetching
      // a history that contains only the question — which read as "my answer vanished".
      if (err instanceof DOMException && err.name === 'AbortError') {
        aborted = true;
        enqueueSnackbar('Stopped', { variant: 'info' });
      } else {
        const msg = err instanceof Error ? err.message : 'Stream failed';
        enqueueSnackbar(`Error: ${msg}`, { variant: 'error' });
      }
    } finally {
      abortRef.current = null;
      setIsStreaming(false);

      if (aborted) {
        // Stopped by the user: the server saved nothing, so there is no persisted
        // turn to hand off to. Leave the question and whatever text had streamed in
        // place — throwing away work the user already saw is the worst outcome, and
        // refetching here would replace it with a transcript containing only the
        // question. It stays until the next send or a reload.
        queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
        return;
      }

      // Refetch history, then clear the optimistic turn ONLY once the persisted
      // messages are actually in the cache.
      //
      // Clearing on a fixed timer (the previous behaviour) raced the refetch: if the
      // network was slower than the timeout, the optimistic turn was removed before
      // the real one arrived and the question vanished from the transcript entirely.
      // Awaiting the refetch makes the handoff deterministic — there is always either
      // an optimistic turn or a persisted one on screen, never neither.
      try {
        await queryClient.refetchQueries({ queryKey: historyKey(sessionId) });
      } catch {
        // Even if the refetch fails, fall through and clear: the message is saved
        // server-side, and leaving a stuck optimistic bubble is worse.
      }
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
      setPendingQuery(null);
      setLiveThinkingSteps([]);
      setLiveAnswer('');
    }
  }, [getEffectiveDocIds, setLatestCitations, enqueueSnackbar, queryClient, modelMode]);

  const handleSend = useCallback(async (overrideQuery?: string) => {
    const query = overrideQuery ?? input.trim();
    if (!query || isStreaming) return;

    let fullQuery = query;
    if (selectedText && !overrideQuery) {
      fullQuery = `Regarding this text: "${selectedText}"\n\n${query}`;
      setSelectedText(null);
    }

    if (!overrideQuery) setInput('');
    setPendingQuery(fullQuery);

    let sessionId = activeChatId;

    if (!sessionId) {
      try {
        const docIds = getEffectiveDocIds();
        const session = await createSession.mutateAsync({
          title: activeDocument?.name ?? 'New Chat',
          document_ids: docIds,
        });
        sessionId = session.id;
        setActiveChatId(sessionId);
      } catch {
        setPendingQuery(null);
        return;
      }
    }

    handleStreamSend(sessionId, fullQuery);
  }, [input, activeChatId, activeDocument, selectedText, createSession, handleStreamSend, setActiveChatId, setSelectedText, getEffectiveDocIds, isStreaming]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isSending = isStreaming || createSession.isPending;

  // ── Auto-resize textarea ──────────────────────────────────────────────
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 150) + 'px';
  }, [input]);

  const contextLabel = selectedDocIds.length > 0
    ? `${selectedDocIds.length} doc${selectedDocIds.length !== 1 ? 's' : ''} selected`
    : activeDocument
      ? activeDocument.name
      : 'All documents';

  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  // Auto-scroll when messages change or when sending
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, isSending, pendingQuery]);

  return (
    <Box
      sx={{
        height: '100%',
        width: '100%',
        flex: 1,
        minWidth: 0,
        display: 'flex',
        flexDirection: 'column',
        bgcolor: isDark ? '#161B22' : '#F6F8FA',
        borderLeft: `1px solid ${border}`,
        overflow: 'hidden',
      }}
    >
      {/* ── Header ──────────────────────────────────────────────────────── */}
      <Box sx={{
        px: 1.75, height: 40, display: 'flex', alignItems: 'center', gap: 0.75, flexShrink: 0,
        borderBottom: `1px solid ${border}`,
      }}>
        <SmartToyRounded sx={{ fontSize: 14, color: '#10B981' }} />
        <Typography sx={{ fontSize: 11.5, fontWeight: 600, flex: 1, color: 'text.primary' }}>
          AI Assistant
        </Typography>
        <Tooltip title={debugOpen ? 'Hide debug info' : 'Show retrieval debug'}>
          <IconButton
            size="small"
            onClick={() => setDebugOpen(!debugOpen)}
            sx={{
              p: 0.35, borderRadius: 1,
              color: debugOpen ? theme.palette.warning.main : 'text.disabled',
              bgcolor: debugOpen ? alpha(theme.palette.warning.main, 0.1) : 'transparent',
              '&:hover': { color: theme.palette.warning.main },
            }}
          >
            <Box component="span" sx={{ fontSize: 9, fontWeight: 800, fontFamily: 'monospace', letterSpacing: -0.5 }}>DBG</Box>
          </IconButton>
        </Tooltip>
      </Box>

      {/* ── Context Header ──────────────────────────────────────────────── */}
      <Box sx={{
        px: 1.5, py: 0.6,
        borderBottom: `1px solid ${border}`,
        bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.015)',
      }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: selectedText ? 0.4 : 0 }}>
          <DescriptionOutlined sx={{ fontSize: 12, color: alpha(theme.palette.primary.main, 0.7) }} />
          <Typography sx={{
            fontSize: 11, fontWeight: 600, color: 'primary.main',
            flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          }}>
            {contextLabel}
          </Typography>
        </Box>
        {selectedText && (
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5, mt: 0.25 }}>
            <PushPin sx={{ fontSize: 10, color: theme.palette.warning.main, mt: 0.2, flexShrink: 0 }} />
            <Typography sx={{ fontSize: 10.5, color: 'text.secondary', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              "{selectedText.slice(0, 80)}{selectedText.length > 80 ? '…' : ''}"
            </Typography>
            <IconButton size="small" onClick={() => setSelectedText(null)} sx={{ p: 0, color: 'text.disabled' }}>
              <Close sx={{ fontSize: 11 }} />
            </IconButton>
          </Box>
        )}
      </Box>



      {/* ── Messages ────────────────────────────────────────────────────── */}
      <Box
        sx={{
          flex: 1, overflowY: 'auto', px: 2, py: 2,
          display: 'flex', flexDirection: 'column',
          alignItems: 'center',
          '&::-webkit-scrollbar': { width: 5 },
          '&::-webkit-scrollbar-track': { background: 'transparent' },
          '&::-webkit-scrollbar-thumb': { bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)', borderRadius: 2 },
          '&::-webkit-scrollbar-thumb:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.18)' : 'rgba(0,0,0,0.18)' },
        }}
      >
        <Box sx={{ width: '100%', maxWidth: 900, display: 'flex', flexDirection: 'column', gap: 1.5, my: 'auto' }}>
        {messages.length === 0 && !isSending && !pendingQuery ? (
          <Box sx={{ py: 3, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', gap: 1.5 }}>
            <Box sx={{
              width: 42, height: 42, borderRadius: '12px',
              bgcolor: alpha(theme.palette.primary.main, isDark ? 0.12 : 0.08),
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              border: `1px solid ${alpha(theme.palette.primary.main, 0.18)}`,
            }}>
              <AutoAwesomeRounded sx={{ fontSize: 20, color: theme.palette.primary.main }} />
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography sx={{ fontSize: '0.98rem', fontWeight: 650, color: 'text.primary', mb: 0.25 }}>
                {activeDocument
                  ? `Ask about ${activeDocument.name}`
                  : selectedDocIds.length > 0
                    ? `Ask about ${selectedDocIds.length} selected document${selectedDocIds.length !== 1 ? 's' : ''}`
                    : 'Ask anything about your documents'}
              </Typography>
              <Typography sx={{ fontSize: '0.78rem', color: 'text.secondary', maxWidth: 440, mx: 'auto', lineHeight: 1.5 }}>
                {activeDocument || selectedDocIds.length > 0
                  ? 'Use quick actions or type a question below to analyze details.'
                  : 'Multi-agent RAG reasoning engine. Ask a question or choose a prompt.'}
              </Typography>
            </Box>

            {/* Quick Action Cards in Empty State */}
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, justifyContent: 'center', maxWidth: 540, mt: 0.5 }}>
              {QUICK_ACTIONS.map((action) => (
                <Box
                  key={action.label}
                  role="button" tabIndex={0}
                  onClick={() => handleSend(action.prompt)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleSend(action.prompt); }}
                  sx={{
                    display: 'flex', alignItems: 'center', gap: 0.75,
                    px: 1.35, py: 0.65, borderRadius: '8px', cursor: 'pointer',
                    bgcolor: isDark ? 'rgba(255,255,255,0.035)' : '#FFFFFF',
                    border: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
                    boxShadow: isDark ? 'none' : '0 1px 4px rgba(0,0,0,0.02)',
                    transition: 'all 0.12s ease',
                    outline: 'none',
                    '&:hover': {
                      borderColor: alpha(theme.palette.primary.main, 0.4),
                      bgcolor: alpha(theme.palette.primary.main, isDark ? 0.08 : 0.04),
                    },
                  }}
                >
                  <action.icon sx={{ fontSize: 13, color: theme.palette.primary.main }} />
                  <Typography variant="body2" fontWeight={600} sx={{ fontSize: 11.5, color: 'text.primary' }}>
                    {action.label}
                  </Typography>
                </Box>
              ))}
            </Box>
          </Box>
        ) : (
          messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} citations={latestCitations} onFollowUp={(text) => { setInput(text); }} />
          ))
        )}

        {/* ── Live streaming: user question + thinking + answer ──────── */}
        {pendingQuery && (
          <>
            {/* Show the user's question immediately */}
            <Box sx={{ display: 'flex', gap: 1, flexDirection: 'row-reverse' }}>
              <Box
                sx={{
                  width: 24, height: 24, borderRadius: '50%', flexShrink: 0,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  bgcolor: alpha(theme.palette.secondary.main, 0.15),
                  mt: 0.25,
                }}
              >
                <PersonRounded sx={{ fontSize: 13, color: theme.palette.secondary.main }} />
              </Box>
              <Box
                sx={{
                  maxWidth: '85%',
                  px: 1.25, py: 0.75,
                  borderRadius: '10px 10px 2px 10px',
                  bgcolor: alpha(theme.palette.primary.main, isDark ? 0.15 : 0.08),
                  border: `1px solid ${alpha(theme.palette.primary.main, 0.15)}`,
                }}
              >
                <Typography sx={{ fontSize: '0.76rem', lineHeight: 1.6, color: theme.palette.text.primary, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                  {pendingQuery}
                </Typography>
              </Box>
            </Box>

            {/* AI response: live thinking + streaming answer */}
            <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
              <Box
                sx={{
                  width: 24, height: 24, borderRadius: '50%', flexShrink: 0,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  bgcolor: alpha(theme.palette.primary.main, 0.12),
                  mt: 0.25,
                }}
              >
                <SmartToyRounded sx={{ fontSize: 13, color: theme.palette.primary.main }} />
              </Box>
              <Box
                sx={{
                  // Full width like the persisted assistant bubble — otherwise a table
                  // renders cramped while streaming, then visibly reflows when the
                  // message is replaced by its saved copy.
                  flex: 1, minWidth: 120, maxWidth: '100%',
                  px: 1.25, py: 0.75,
                  borderRadius: '10px 10px 10px 2px',
                  bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
                  '& table': { display: 'block', overflowX: 'auto', maxWidth: '100%' },
                  '& pre': { overflowX: 'auto', maxWidth: '100%' },
                }}
              >
                {/* Live thinking panel */}
                {liveThinkingSteps.length > 0 && (
                  <ThinkingPanel
                    steps={liveThinkingSteps}
                    isActive={isStreaming && !liveAnswer}
                    defaultExpanded={true}
                  />
                )}

                {/* Streaming answer text */}
                {liveAnswer ? (
                  <CitationContent content={liveAnswer} citations={latestCitations} />
                ) : (
                  /* Bouncing dots while waiting for answer */
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, py: 0.25 }}>
                    {[0, 1, 2].map((i) => (
                      <Box
                        key={i}
                        sx={{
                          width: 6, height: 6, borderRadius: '50%',
                          bgcolor: theme.palette.primary.main,
                          opacity: 0.5,
                          animation: 'typingBounce 1.2s ease-in-out infinite',
                          animationDelay: `${i * 0.15}s`,
                          '@keyframes typingBounce': {
                            '0%, 60%, 100%': { transform: 'translateY(0)', opacity: 0.3 },
                            '30%': { transform: 'translateY(-6px)', opacity: 1 },
                          },
                        }}
                      />
                    ))}
                  </Box>
                )}
              </Box>
            </Box>
          </>
        )}

        <div ref={messagesEndRef} />
        </Box>
      </Box>

      {/* ── Debug Panel ────────────────────────────────────────────────── */}
      <DebugPanel
        open={debugOpen}
        onClose={() => setDebugOpen(false)}
        citations={latestCitations}
        retrievalTimeMs={lastResponse.retrievalTimeMs}
        generationTimeMs={lastResponse.generationTimeMs}
        totalTimeMs={lastResponse.totalTimeMs}
        confidenceScore={lastResponse.confidenceScore}
        confidenceLevel={lastResponse.confidenceLevel}
        hallucinationRisk={lastResponse.hallucinationRisk}
      />

      {/* ── Input ───────────────────────────────────────────────────────── */}
      <Box sx={{ px: 2, pt: 1.25, pb: 1.5, flexShrink: 0, borderTop: `1px solid ${border}`, display: 'flex', justifyContent: 'center' }}>
        <Box sx={{ width: '100%', maxWidth: 900 }}>
          <Box
            sx={{
              display: 'flex', alignItems: 'flex-end', gap: 1,
              px: 2, py: 1.25, borderRadius: '16px',
              bgcolor: isDark ? 'rgba(255,255,255,0.05)' : '#FFFFFF',
              border: `1.5px solid ${isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'}`,
              transition: 'all 0.2s cubic-bezier(0.4, 0, 0.2, 1)',
              boxShadow: isDark ? 'none' : '0 2px 12px rgba(0,0,0,0.03)',
              '&:hover': {
                borderColor: alpha(theme.palette.primary.main, 0.4),
              },
              '&:focus-within': {
                borderColor: theme.palette.primary.main,
                boxShadow: `0 0 0 4px ${alpha(theme.palette.primary.main, 0.14)}, 0 4px 20px ${alpha(theme.palette.primary.main, 0.08)}`,
              },
            }}
          >
          <Box
            component="textarea"
            ref={textareaRef}
            data-workspace-chat-input
            value={input}
            onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={activeDocument ? `Ask about ${activeDocument.name}…` : 'Ask your documents…'}
            rows={1}
            aria-label="Chat input"
            sx={{
              flex: 1, border: 'none', outline: 'none', resize: 'none',
              background: 'transparent', color: 'text.primary',
              fontFamily: 'inherit', fontSize: '0.98rem', lineHeight: 1.55,
              minHeight: 28, maxHeight: 160, overflowY: 'auto',
              '&::placeholder': { color: isDark ? 'rgba(255,255,255,0.35)' : 'rgba(0,0,0,0.4)', fontSize: '0.96rem' },
            }}
          />
          {isStreaming ? (
            <Tooltip title="Stop generating">
              <IconButton
                size="small"
                color="error"
                onClick={handleStop}
                aria-label="Stop generating"
                sx={{
                  width: 36, height: 36, borderRadius: '50%', flexShrink: 0,
                  bgcolor: alpha(theme.palette.error.main, 0.12),
                  border: `1px solid ${alpha(theme.palette.error.main, 0.3)}`,
                  '&:hover': { bgcolor: alpha(theme.palette.error.main, 0.22) },
                }}
              >
                <StopRounded sx={{ fontSize: 18 }} />
              </IconButton>
            </Tooltip>
          ) : (
            <IconButton
              size="small"
              onClick={() => handleSend()}
              disabled={!input.trim() || isSending}
              aria-label="Send message"
              sx={{
                width: 36, height: 36, borderRadius: '50%', flexShrink: 0,
                bgcolor: (!input.trim() || isSending) ? isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)' : theme.palette.primary.main,
                color: (!input.trim() || isSending) ? 'text.disabled' : '#fff',
                boxShadow: (!input.trim() || isSending) ? 'none' : `0 3px 12px ${alpha(theme.palette.primary.main, 0.4)}`,
                transition: 'all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1)',
                '&:hover': { bgcolor: (!input.trim() || isSending) ? undefined : theme.palette.primary.dark, transform: (!input.trim() || isSending) ? undefined : 'scale(1.08)' },
                '&.Mui-disabled': { bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.06)', color: 'text.disabled' },
              }}
            >
              <Send sx={{ fontSize: 16 }} />
            </IconButton>
          )}
          </Box>

          {/* ── Model tier picker (mirrors the Agent's composer) ────────── */}
          <Box sx={{ display: 'flex', alignItems: 'center', mt: 0.75, px: 0.5 }}>
            <Box
              role="button"
              tabIndex={0}
              aria-haspopup="menu"
              onClick={(e: React.MouseEvent<HTMLElement>) => setModelAnchor(e.currentTarget)}
              onKeyDown={(e: React.KeyboardEvent<HTMLElement>) => {
                if (e.key === 'Enter' || e.key === ' ') setModelAnchor(e.currentTarget);
              }}
              sx={{
                display: 'flex', alignItems: 'center', gap: 0.4,
                px: 1, py: 0.4, borderRadius: 1.5, cursor: 'pointer',
                fontSize: 11.5, fontWeight: 600, color: 'text.secondary',
                transition: 'all .15s',
                '&:hover': {
                  bgcolor: alpha(theme.palette.text.primary, 0.06),
                  color: 'text.primary',
                },
                outline: 'none',
                '&:focus-visible': { boxShadow: `0 0 0 2px ${theme.palette.primary.main}` },
              }}
            >
              {modelLabel}
              <KeyboardArrowDownRounded sx={{ fontSize: 14 }} />
            </Box>
          </Box>
          <Menu
            anchorEl={modelAnchor}
            open={Boolean(modelAnchor)}
            onClose={() => setModelAnchor(null)}
            anchorOrigin={{ vertical: 'top', horizontal: 'left' }}
            transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}
            slotProps={{ paper: { sx: { borderRadius: 2, minWidth: 260, mt: -0.5 } } }}
          >
            {MODEL_OPTS.map((o) => (
              <MenuItem
                key={o.value}
                selected={o.value === modelMode}
                onClick={() => { setModelMode(o.value); setModelAnchor(null); }}
                sx={{ py: 0.9, alignItems: 'flex-start', flexDirection: 'column', gap: 0.15 }}
              >
                <Typography sx={{ fontSize: 13, fontWeight: 600 }}>{o.label}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ fontSize: 10.5 }}>
                  {o.hint}
                </Typography>
              </MenuItem>
            ))}
          </Menu>
          <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10, mt: 0.5, display: 'block', textAlign: 'center' }}>
            Enter to send · Shift+Enter for new line
          </Typography>
        </Box>
      </Box>
    </Box>
  );
}

/* ── Message Bubble with Inline Citations + Thinking Panel ────────────────── */
function MessageBubble({ message, citations, onFollowUp }: { message: ChatMessage; citations: Citation[]; onFollowUp?: (text: string) => void }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isUser = message.role === 'user';

  return (
    <Box sx={{ display: 'flex', gap: 1, flexDirection: isUser ? 'row-reverse' : 'row' }}>
      {/* Avatar */}
      <Box
        sx={{
          width: 24, height: 24, borderRadius: '50%', flexShrink: 0,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          bgcolor: isUser
            ? alpha(theme.palette.secondary.main, 0.15)
            : alpha(theme.palette.primary.main, 0.12),
          mt: 0.25,
        }}
      >
        {isUser
          ? <PersonRounded sx={{ fontSize: 13, color: theme.palette.secondary.main }} />
          : <SmartToyRounded sx={{ fontSize: 13, color: theme.palette.primary.main }} />
        }
      </Box>

      {/* Bubble */}
      <Box
        sx={{
          maxWidth: '85%',
          px: 1.25, py: 0.75,
          borderRadius: isUser ? '10px 10px 2px 10px' : '10px 10px 10px 2px',
          bgcolor: isUser
            ? alpha(theme.palette.primary.main, isDark ? 0.15 : 0.08)
            : isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
          border: `1px solid ${isUser ? alpha(theme.palette.primary.main, 0.15) : 'transparent'}`,
        }}
      >
        {/* Thinking panel (collapsed for past messages) */}
        {!isUser && message.thinking_steps && message.thinking_steps.length > 0 && (
          <ThinkingPanel
            steps={message.thinking_steps}
            isActive={false}
            defaultExpanded={false}
          />
        )}

        {/* Content with inline citations */}
        {isUser ? (
          <Typography sx={{ fontSize: '0.76rem', lineHeight: 1.6, color: theme.palette.text.primary, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {message.content}
          </Typography>
        ) : (
          <CitationContent content={message.content} citations={citations} />
        )}

        {/* Timing meta */}
        {!isUser && (message.retrieval_time_ms || message.generation_time_ms) && (
          <Box sx={{ display: 'flex', gap: 0.5, mt: 0.5, flexWrap: 'wrap' }}>
            {message.retrieval_time_ms != null && (
              <Chip
                label={`⚡ ${(message.retrieval_time_ms / 1000).toFixed(1)}s`}
                size="small"
                sx={{ height: 16, fontSize: '0.52rem', bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)' }}
              />
            )}
            {message.generation_time_ms != null && (
              <Chip
                label={`🧠 ${(message.generation_time_ms / 1000).toFixed(1)}s`}
                size="small"
                sx={{ height: 16, fontSize: '0.52rem', bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)' }}
              />
            )}
          </Box>
        )}

        {/* Follow-up suggestions */}
        {!isUser && message.follow_up_suggestions && onFollowUp && (
          <FollowUpSuggestions
            suggestions={message.follow_up_suggestions}
            onSelect={onFollowUp}
          />
        )}
      </Box>
    </Box>
  );
}

/* ── Markdown Renderer ─────────────────────────────────────────────────────── */
function renderInline(s: string, baseKey: number, theme: ReturnType<typeof useTheme>, isDark: boolean): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const re = /(`[^`]+`)|(\*\*([^*]+)\*\*)|(\*([^*]+)\*)/g;
  let last = 0, ki = 0, m;
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) parts.push(<span key={`${baseKey}-${ki++}`}>{s.slice(last, m.index)}</span>);
    if (m[1]) parts.push(
      <Box key={`${baseKey}-${ki++}`} component="code" sx={{ fontFamily: 'monospace', fontSize: '0.85em', bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.07)', px: 0.5, py: 0.1, borderRadius: '4px' }}>
        {m[1].slice(1, -1)}
      </Box>
    );
    else if (m[2]) parts.push(<strong key={`${baseKey}-${ki++}`}>{m[3]}</strong>);
    else if (m[4]) parts.push(<em key={`${baseKey}-${ki++}`}>{m[5]}</em>);
    last = re.lastIndex;
  }
  if (last < s.length) parts.push(<span key={`${baseKey}-${ki++}`}>{s.slice(last)}</span>);
  return parts;
}

function isTableRow(line: string): boolean {
  return line.trim().startsWith('|') && line.trim().endsWith('|');
}
function isSeparatorRow(line: string): boolean {
  return /^\|[-| :]+\|$/.test(line.trim());
}

function MarkdownContent({ text }: { text: string }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  // Split into blocks: table groups vs other lines
  const lines = text.split('\n');
  const blocks: Array<{ type: 'table'; lines: string[] } | { type: 'line'; line: string }> = [];

  let i = 0;
  while (i < lines.length) {
    if (isTableRow(lines[i])) {
      const tableLines: string[] = [];
      while (i < lines.length && isTableRow(lines[i])) {
        tableLines.push(lines[i]);
        i++;
      }
      blocks.push({ type: 'table', lines: tableLines });
    } else {
      blocks.push({ type: 'line', line: lines[i] });
      i++;
    }
  }

  return (
    <Box sx={{ fontSize: '0.76rem', lineHeight: 1.7, color: theme.palette.text.primary, wordBreak: 'break-word' }}>
      {blocks.map((block, bi) => {
        if (block.type === 'table') {
          // Parse table rows, skip separator rows
          const dataRows = block.lines.filter(l => !isSeparatorRow(l));
          if (dataRows.length === 0) return null;

          const parseRow = (l: string) =>
            l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());

          const [headerRow, ...bodyRows] = dataRows;
          const headers = parseRow(headerRow);

          return (
            <Box key={bi} sx={{ overflowX: 'auto', my: 1 }}>
              <Box
                component="table"
                sx={{
                  width: '100%', borderCollapse: 'collapse',
                  fontSize: '0.75rem', lineHeight: 1.5,
                  border: `1px solid ${isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'}`,
                  borderRadius: '6px', overflow: 'hidden',
                }}
              >
                <Box component="thead">
                  <Box component="tr">
                    {headers.map((h, hi) => (
                      <Box
                        key={hi}
                        component="th"
                        sx={{
                          px: 1.25, py: 0.65,
                          textAlign: 'left', fontWeight: 700,
                          bgcolor: isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.05)',
                          borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'}`,
                          whiteSpace: 'nowrap',
                          color: theme.palette.text.primary,
                        }}
                      >
                        {renderInline(h, bi * 1000 + hi, theme, isDark)}
                      </Box>
                    ))}
                  </Box>
                </Box>
                <Box component="tbody">
                  {bodyRows.map((row, ri) => {
                    const cells = parseRow(row);
                    return (
                      <Box
                        key={ri}
                        component="tr"
                        sx={{
                          '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.025)' },
                          '&:last-child td': { borderBottom: 'none' },
                        }}
                      >
                        {cells.map((cell, ci) => (
                          <Box
                            key={ci}
                            component="td"
                            sx={{
                              px: 1.25, py: 0.55,
                              borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)'}`,
                              color: theme.palette.text.primary,
                              verticalAlign: 'top',
                            }}
                          >
                            {renderInline(cell, bi * 10000 + ri * 100 + ci, theme, isDark)}
                          </Box>
                        ))}
                      </Box>
                    );
                  })}
                </Box>
              </Box>
            </Box>
          );
        }

        // Regular line
        const line = block.line;
        const isH1 = /^#\s+/.test(line);
        const isH2 = /^##\s+/.test(line);
        const isH3 = /^###\s+/.test(line);
        const isBullet = /^[-*•]\s+/.test(line);
        const isCode = /^```/.test(line.trim());

        if (isCode) return null; // skip fence markers (handled above via blocks in a future pass)
        const clean = isH1 ? line.replace(/^#\s+/, '') : isH2 ? line.replace(/^##\s+/, '') : isH3 ? line.replace(/^###\s+/, '') : isBullet ? line.replace(/^[-*•]\s+/, '') : line;

        if (isH1) return <Typography key={bi} variant="subtitle1" fontWeight={800} sx={{ mt: 1.5, mb: 0.5, fontSize: '0.85rem', color: theme.palette.text.primary }}>{renderInline(clean, bi, theme, isDark)}</Typography>;
        if (isH2) return <Typography key={bi} variant="subtitle2" fontWeight={700} sx={{ mt: 1.5, mb: 0.5, fontSize: '0.78rem', color: theme.palette.text.primary }}>{renderInline(clean, bi, theme, isDark)}</Typography>;
        if (isH3) return <Typography key={bi} variant="body2" fontWeight={700} sx={{ mt: 1, mb: 0.25, fontSize: '0.75rem', color: theme.palette.text.primary }}>{renderInline(clean, bi, theme, isDark)}</Typography>;
        if (isBullet) return (
          <Box key={bi} sx={{ display: 'flex', gap: 0.75, mb: 0.35, alignItems: 'flex-start' }}>
            <Box sx={{ width: 4, height: 4, borderRadius: '50%', flexShrink: 0, mt: '8px', bgcolor: alpha(theme.palette.primary.main, 0.7) }} />
            <Typography variant="body2" sx={{ fontSize: '0.76rem', lineHeight: 1.7, color: theme.palette.text.primary }}>{renderInline(clean, bi, theme, isDark)}</Typography>
          </Box>
        );
        if (!clean.trim()) return <Box key={bi} sx={{ height: 5 }} />;
        return <Typography key={bi} variant="body2" sx={{ fontSize: '0.76rem', lineHeight: 1.75, mb: 0.15, color: theme.palette.text.primary, wordBreak: 'break-word' }}>{renderInline(clean, bi, theme, isDark)}</Typography>;
      })}
    </Box>
  );
}

/* ── Inline Citation Rendering ────────────────────────────────────────────── */
function CitationContent({ content, citations }: { content: string; citations: Citation[] }) {
  const parts = parseContentWithCitations(content);

  // Rebuild text segments with citation chips inline
  return (
    <Box sx={{ fontSize: '0.76rem', lineHeight: 1.7, wordBreak: 'break-word' }}>
      {parts.map((part, i) => {
        if (part.type === 'text') {
          return <MarkdownContent key={i} text={part.text} />;
        }
        // Citation chip
        const citation = citations[part.index - 1]; // 1-indexed
        return (
          <CitationChip key={i} index={part.index} citation={citation} />
        );
      })}
    </Box>
  );
}

function CitationChip({ index, citation }: { index: number; citation?: Citation }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const setScrollToPage = useWorkspaceStore((s) => s.setScrollToPage);

  const handleClick = (e: React.MouseEvent<HTMLElement>) => {
    setAnchorEl(e.currentTarget as HTMLElement);
    // Scroll PDF to citation's page
    if (citation?.page_number) {
      setScrollToPage(citation.page_number);
    }
  };

  return (
    <>
      <Chip
        component="span"
        label={`${index}`}
        size="small"
        onClick={handleClick}
        onMouseEnter={(e) => setAnchorEl(e.currentTarget as HTMLElement)}
        onMouseLeave={() => setAnchorEl(null)}
        sx={{
          height: 16, fontSize: '0.55rem', fontWeight: 700,
          mx: 0.2, cursor: 'pointer', verticalAlign: 'super',
          bgcolor: alpha(theme.palette.info.main, isDark ? 0.15 : 0.08),
          color: theme.palette.info.main,
          border: `1px solid ${alpha(theme.palette.info.main, 0.2)}`,
          '& .MuiChip-label': { px: 0.5 },
          '&:hover': {
            bgcolor: alpha(theme.palette.info.main, isDark ? 0.25 : 0.15),
          },
        }}
      />
      {/* Citation popover */}
      <Popover
        open={Boolean(anchorEl) && Boolean(citation)}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
        transformOrigin={{ vertical: 'top', horizontal: 'center' }}
        disableRestoreFocus
        sx={{
          pointerEvents: 'none',
          '& .MuiPopover-paper': {
            pointerEvents: 'auto',
            maxWidth: 280, p: 1.5,
            borderRadius: '8px',
            bgcolor: isDark ? '#1E293B' : '#fff',
            border: `1px solid ${isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.08)'}`,
            boxShadow: isDark ? '0 8px 32px rgba(0,0,0,0.6)' : '0 8px 32px rgba(0,0,0,0.12)',
          },
        }}
      >
        {citation && (
          <Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.75 }}>
              <FormatQuote sx={{ fontSize: 14, color: theme.palette.info.main }} />
              <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, color: theme.palette.info.main }}>
                Source {index}
              </Typography>
              {citation.page_number && (
                <Chip
                  label={`Page ${citation.page_number}`}
                  size="small"
                  sx={{ height: 16, fontSize: '0.52rem', fontWeight: 600, bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.04)' }}
                />
              )}
              <Chip
                label={`Score: ${(citation.score * 100).toFixed(0)}%`}
                size="small"
                sx={{ height: 16, fontSize: '0.52rem', fontWeight: 600, bgcolor: alpha(theme.palette.success.main, 0.1), color: theme.palette.success.main }}
              />
            </Box>
            <Typography sx={{ fontSize: '0.65rem', fontWeight: 600, color: 'text.secondary', mb: 0.5 }}>
              {citation.document_name}
            </Typography>
            <Typography sx={{
              fontSize: '0.64rem', color: 'text.secondary', lineHeight: 1.6,
              maxHeight: 100, overflow: 'auto',
              p: 1, borderRadius: '4px',
              bgcolor: isDark ? 'rgba(0,0,0,0.2)' : 'rgba(0,0,0,0.03)',
              fontStyle: 'italic',
            }}>
              "{citation.text_snippet}"
            </Typography>
          </Box>
        )}
      </Popover>
    </>
  );
}
