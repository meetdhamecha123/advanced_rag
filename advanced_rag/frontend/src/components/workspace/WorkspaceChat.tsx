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
import RichMarkdown from '@/components/common/RichMarkdown';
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
    // The key must describe WHICH documents are in scope — never HOW they were chosen.
    //
    // It used to be prefixed (`sel:<id>` vs `doc:<id>`), so ticking the checkbox on the
    // document that was ALREADY open flipped the key even though the scope was
    // identical. That fired the reset effect below mid-conversation, nulled
    // activeChatId, and started a fresh session — which is why asking a follow-up
    // ("what was my previous question?") showed an empty transcript: the turns were
    // still saved, but under the previous session id.
    //
    // Deriving it from the SAME ids the query actually uses makes those two states one
    // key, so the session survives. (Copy before sorting: selectedDocIds is live Zustand
    // state and Array.sort mutates in place.)
    const ids = selectedDocIds.length > 0
      ? selectedDocIds
      : activeDocument ? [activeDocument.id] : [];
    return ids.length ? [...ids].sort().join(',') : 'all';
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
  // True once the answer has fully streamed and the backend is verifying it against the
  // sources (~10-15s of extra LLM work before the terminal `done` event). The turn is
  // still open, but "stop" must NOT be offered here: the assistant message is persisted
  // only when the stream completes, so aborting during verification throws away the
  // answer already on screen.
  const [isVerifying, setIsVerifying] = useState(false);
  // A question typed while the previous turn was still verifying. Held here (a ref, so
  // it survives re-renders without triggering one) and fired when that turn closes.
  const queuedQueryRef = useRef<string | null>(null);
  // Mirrors isStreaming SYNCHRONOUSLY. The queued-question dispatch runs from a
  // setTimeout that can fire before React commits the re-render, so a guard reading
  // the state variable would still see the old `true`, re-queue the message, and drop
  // it (nothing would fire it again). A ref updates immediately, so the guard is exact.
  const isStreamingRef = useRef(false);
  // Lets the stream's `finally` call handleSend without a declaration cycle
  // (handleSend depends on handleStreamSend, which owns that `finally`).
  const handleSendRef = useRef<((q?: string) => void) | null>(null);

  // Lets the user abort a long answer mid-stream. Without it a slow question holds
  // the composer hostage until the backend finishes.
  const abortRef = useRef<AbortController | null>(null);

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  // ── Send Message (SSE Streaming) ──────────────────────────────────
  const handleStreamSend = useCallback(async (sessionId: string, query: string) => {
    isStreamingRef.current = true;
    setIsStreaming(true);
    setIsVerifying(false);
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
      // `event: done` is the protocol's terminal event; stop on IT rather than waiting
      // for the socket to close (a proxy can hold it open after the last byte).
      let complete = false;

      // Parse whole SSE FRAMES, not lines.
      //
      // A frame is "event: <name>\ndata: <json>\n\n" — its two lines must be read
      // together, and a network chunk can land anywhere, including between them. The
      // previous line-by-line parser held the event name in a variable across lines,
      // which made correctness depend on where TCP happened to split the stream: when a
      // chunk ended right after "event: done", the name was lost and the following
      // "data:" line was mistaken for a plain text chunk. The terminal event vanished,
      // `complete` never flipped, `finally` never ran — red stop button stuck on screen
      // with no timing chips, intermittently.
      //
      // Splitting on the blank-line frame delimiter and buffering the trailing partial
      // frame removes that entire class of bug: a frame is only ever parsed once it is
      // complete, so chunk boundaries cannot affect the result.
      while (!complete) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() ?? '';   // keep the incomplete trailing frame

        for (const frame of frames) {
          let eventName = '';
          let payload = '';
          for (const line of frame.split('\n')) {
            if (line.startsWith('event:')) eventName = line.slice(6).trim();
            else if (line.startsWith('data:')) payload += line.slice(5).trim();
          }
          if (!payload) continue;      // keep-alive comment (": ping") or empty frame

          let data: Record<string, unknown>;
          try {
            data = JSON.parse(payload);
          } catch {
            continue;                  // malformed frame — skip, never abort the stream
          }

          if (eventName === 'thinking') {
            setLiveThinkingSteps((prev) => [...prev, data as never]);
            // The validator runs only after synthesis has finished streaming, so this
            // step marks the answer as complete and the turn as post-processing.
            if ((data as { agent?: string }).agent === 'validator') setIsVerifying(true);
          } else if (eventName === 'done') {
            const d = data as Record<string, number | string | undefined> & { citations?: unknown[] };
            if (d.citations?.length) setLatestCitations(d.citations as never);
            setLastResponse({
              retrievalTimeMs: d.retrieval_time_ms as number,
              generationTimeMs: d.total_time_ms as number,
              totalTimeMs: d.total_time_ms as number,
              confidenceScore: d.confidence_score as number,
              confidenceLevel: d.confidence_level as string,
              hallucinationRisk: d.hallucination_risk as string,
            });
            complete = true;           // terminal — stop reading, don't await close
          } else if (eventName === 'error') {
            enqueueSnackbar(`Error: ${data.error}`, { variant: 'error' });
          } else if (typeof data.text === 'string') {
            setLiveAnswer((prev) => prev + data.text);
          }
        }
      }

      // Terminal event seen (or the body ended): release the socket so the browser
      // isn't left holding a half-open stream.
      try { await reader.cancel(); } catch { /* already closed */ }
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
      isStreamingRef.current = false;
      setIsStreaming(false);
      setIsVerifying(false);

      // NOTE: no `return` in this block. A return inside `finally` discards any
      // in-flight exception, so the two outcomes are branched with if/else instead.
      if (aborted) {
        // Stopped by the user: the server saved nothing, so there is no persisted
        // turn to hand off to. Leave the question and whatever text had streamed in
        // place — throwing away work the user already saw is the worst outcome, and
        // refetching here would replace it with a transcript containing only the
        // question. It stays until the next send or a reload.
        queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
      } else {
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

      // Turn closed — send anything the user typed while it was verifying.
      const queued = queuedQueryRef.current;
      if (queued) {
        queuedQueryRef.current = null;
        // Next tick, so this turn's state resets commit before the new one starts.
        setTimeout(() => handleSendRef.current?.(queued), 0);
      }
    }
  }, [getEffectiveDocIds, setLatestCitations, enqueueSnackbar, queryClient, modelMode]);

  const handleSend = useCallback(async (overrideQuery?: string) => {
    const query = overrideQuery ?? input.trim();
    if (!query) return;

    // A turn is still open. This is almost always the VERIFYING window: the answer has
    // finished rendering and the backend is only checking it against the sources, so
    // making the user sit through ~10s of post-processing before they can ask the next
    // question is pure friction.
    //
    // The in-flight stream cannot simply be aborted — chat_service persists the
    // assistant message only when the stream completes, so cancelling would throw away
    // the answer already on screen. Instead the question is accepted immediately and
    // queued; the stream's `finally` fires it the moment the turn closes.
    if (isStreamingRef.current) {
      queuedQueryRef.current = query;
      if (!overrideQuery) setInput('');
      enqueueSnackbar('Queued — sending as soon as this answer is verified', {
        variant: 'info', autoHideDuration: 2500,
      });
      return;
    }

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
  }, [input, activeChatId, activeDocument, selectedText, createSession, handleStreamSend, setActiveChatId, setSelectedText, getEffectiveDocIds, enqueueSnackbar]);

  // Keep the ref pointing at the latest handleSend so the stream's `finally` always
  // fires the queued question with current state (session id, doc scope, model tier).
  useEffect(() => { handleSendRef.current = handleSend; }, [handleSend]);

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
                <Typography sx={{ fontSize: '0.85rem', lineHeight: 1.65, color: theme.palette.text.primary, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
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
          {isStreaming && isVerifying ? (
            // Answer is complete; only source-verification is still running. Keep a
            // WORKING send button here — the previous build showed a decorative
            // indicator instead, which silently blocked the next question for ~10s.
            // Sending now queues the question and fires it the instant the turn closes.
            // (No stop button: aborting would discard the answer, which is persisted
            // only when the stream completes.)
            <Tooltip title="Answer complete — verifying sources. You can ask the next question.">
              <span>
                <IconButton
                  size="small"
                  onClick={() => handleSend()}
                  disabled={!input.trim()}
                  aria-label="Send message"
                  sx={{
                    width: 36, height: 36, borderRadius: '50%', flexShrink: 0,
                    bgcolor: input.trim() ? theme.palette.primary.main : alpha(theme.palette.primary.main, 0.1),
                    color: input.trim() ? '#fff' : 'primary.main',
                    border: `1px solid ${alpha(theme.palette.primary.main, 0.28)}`,
                    '&:hover': { bgcolor: input.trim() ? theme.palette.primary.dark : alpha(theme.palette.primary.main, 0.18) },
                    '&.Mui-disabled': {
                      bgcolor: alpha(theme.palette.primary.main, 0.1),
                      color: alpha(theme.palette.primary.main, 0.55),
                    },
                  }}
                >
                  {input.trim() ? (
                    <Send sx={{ fontSize: 16 }} />
                  ) : (
                    <AutoAwesomeRounded
                      sx={{
                        fontSize: 17,
                        animation: 'verifySpark 1.4s ease-in-out infinite',
                        '@keyframes verifySpark': {
                          '0%,100%': { opacity: 0.4, transform: 'scale(0.88)' },
                          '50%': { opacity: 1, transform: 'scale(1.08)' },
                        },
                      }}
                    />
                  )}
                </IconButton>
              </span>
            </Tooltip>
          ) : isStreaming ? (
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
    // minWidth:0 lets the bubble's overflow containers actually clip — without it a wide
    // table stretches this row and scrolls the whole chat column sideways.
    <Box sx={{ display: 'flex', gap: 1, minWidth: 0, flexDirection: isUser ? 'row-reverse' : 'row' }}>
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

      {/* Bubble.
          A question reads better as a compact bubble, but an ANSWER carries tables, code
          blocks and long lists — an 85% cap squeezed a wide table into a strip and clipped
          its columns. Assistant answers take the full column (matching the Agent surface). */}
      <Box
        sx={{
          maxWidth: isUser ? '85%' : '100%',
          minWidth: 0,
          flex: isUser ? '0 1 auto' : 1,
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
          <Typography sx={{ fontSize: '0.85rem', lineHeight: 1.65, color: theme.palette.text.primary, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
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

/* ── Inline Citation Rendering ────────────────────────────────────────────── */
/** Assistant answer body. RichMarkdown parses the message WHOLE (remark/rehype) and
 *  resolves [n] markers at the leaf level, so a citation stays inside its sentence,
 *  paragraph or table cell instead of splitting the block it lives in. */
function CitationContent({ content, citations }: { content: string; citations: Citation[] }) {
  return (
    <RichMarkdown
      content={content}
      renderCitation={(index, key) => (
        <CitationChip key={key} index={index} citation={citations[index - 1]} />
      )}
    />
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
