/**
 * Agent — autonomous agentic surface for POST /agent/run/stream.
 *
 * A think → act → observe loop streams its live "thinking process" over SSE.
 * Features:
 *   • Live reasoning timeline (every step + tool call, as it happens)
 *   • Stop button — abort a running loop mid-flight (AbortController)
 *   • Persistent chat history — sessions saved to localStorage, browsable from
 *     a collapsible left-hand History panel (toggle via the history icon)
 */

import { memo, useCallback, useEffect, useRef, useState } from 'react';
import {
  Box, Paper, Typography, TextField, IconButton, Chip, CircularProgress, Collapse,
  Tooltip, Divider,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';
import {
  SendRounded, StopRounded, BoltRounded, AutoAwesomeRounded,
  ExpandMoreRounded, ExpandLessRounded, CheckCircleRounded, ErrorRounded,
  RadioButtonUncheckedRounded, BuildRounded, HistoryRounded, AddRounded,
  DeleteOutlineRounded, ChatBubbleOutlineRounded,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';

import MarkdownRenderer from '@/components/common/MarkdownRenderer';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import { getConnectionStatus } from '@/api/integrations';
import {
  runAgentStream, getPending, confirmPending, cancelPending,
  type PendingConfirmation, type ThinkingEvent, type ActionEvent,
} from '@/api/agent';
import { useAgentStore, type AgentMessage, type TimelineItem } from '@/stores/useAgentStore';

const EXAMPLES = [
  'Send a friendly greeting to all my Slack channels',
  'List every PDF in my Google Drive with name and size',
  'Send Week 1 Lecture Material.pdf from Drive to the Slack social channel',
];

// ── Merge helpers — fold "running → done/failed" updates onto the same row ─────

function mergeThinking(timeline: TimelineItem[], ev: ThinkingEvent): TimelineItem[] {
  if (ev.status !== 'running') {
    for (let i = timeline.length - 1; i >= 0; i--) {
      const it = timeline[i];
      if (it.kind === 'thinking' && it.phase === ev.phase && it.status === 'running') {
        const copy = [...timeline];
        copy[i] = { kind: 'thinking', ...ev };
        return copy;
      }
    }
  }
  return [...timeline, { kind: 'thinking', ...ev }];
}

function mergeAction(timeline: TimelineItem[], ev: ActionEvent): TimelineItem[] {
  if (ev.status !== 'running') {
    for (let i = timeline.length - 1; i >= 0; i--) {
      const it = timeline[i];
      if (it.kind === 'action' && it.provider === ev.provider && it.action === ev.action && it.status === 'running') {
        const copy = [...timeline];
        copy[i] = { kind: 'action', ...ev };
        return copy;
      }
    }
  }
  return [...timeline, { kind: 'action', ...ev }];
}

function timeAgo(ts: number): string {
  const s = Math.floor((Date.now() - ts) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

// ── Status marker ─────────────────────────────────────────────────────────────

function StatusMarker({ status }: { status: string }) {
  const theme = useTheme();
  if (status === 'running')
    return <CircularProgress size={13} thickness={6} sx={{ color: theme.palette.primary.main }} />;
  if (status === 'failed')
    return <ErrorRounded sx={{ fontSize: 15, color: theme.palette.error.main }} />;
  if (status === 'completed' || status === 'done')
    return <CheckCircleRounded sx={{ fontSize: 15, color: theme.palette.success.main }} />;
  return <RadioButtonUncheckedRounded sx={{ fontSize: 14, color: theme.palette.text.disabled }} />;
}

// ── Live thinking-process timeline ────────────────────────────────────────────

const ThinkingTimeline = memo(function ThinkingTimeline({ items, streaming }: { items: TimelineItem[]; streaming?: boolean }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [open, setOpen] = useState(!!streaming);
  if (!items.length) return null;

  const paperBg = isDark ? '#101216' : '#fff';
  const lineColor = alpha(theme.palette.text.primary, isDark ? 0.12 : 0.1);

  return (
    <Paper
      variant="outlined"
      sx={{
        mt: 1, p: 1.25,
        borderColor: alpha(theme.palette.primary.main, 0.25),
        bgcolor: alpha(theme.palette.primary.main, isDark ? 0.05 : 0.03),
      }}
    >
      <Box
        onClick={() => setOpen((o) => !o)}
        sx={{ display: 'flex', alignItems: 'center', gap: 1, cursor: 'pointer', userSelect: 'none' }}
      >
        <AutoAwesomeRounded
          sx={{
            fontSize: 16, color: theme.palette.primary.main,
            ...(streaming && {
              animation: 'agentpulse 1.2s ease-in-out infinite',
              '@keyframes agentpulse': { '0%, 100%': { opacity: 0.4 }, '50%': { opacity: 1 } },
            }),
          }}
        />
        <Typography variant="caption" sx={{ fontWeight: 600, color: theme.palette.text.secondary }}>
          {streaming ? 'Thinking…' : `Reasoning · ${items.length} step${items.length === 1 ? '' : 's'}`}
        </Typography>
        <Box sx={{ ml: 'auto', display: 'flex', alignItems: 'center', color: theme.palette.text.disabled }}>
          {open ? <ExpandLessRounded sx={{ fontSize: 18 }} /> : <ExpandMoreRounded sx={{ fontSize: 18 }} />}
        </Box>
      </Box>

      <Collapse in={open}>
        <Box
          sx={{
            position: 'relative', mt: 1,
            '&::before': {
              content: '""', position: 'absolute', left: 10, top: 6, bottom: 6,
              width: 2, bgcolor: lineColor,
            },
          }}
        >
          {items.map((it, i) => (
            <Box key={i} sx={{ position: 'relative', pl: 3.5, py: 0.6, minHeight: 22 }}>
              <Box
                sx={{
                  position: 'absolute', left: 0, top: 6, width: 22, height: 22,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  borderRadius: '50%', bgcolor: paperBg, fontSize: 12,
                }}
              >
                {it.kind === 'action'
                  ? <BuildRounded sx={{ fontSize: 14, color: theme.palette.text.secondary }} />
                  : <span>{it.icon || '•'}</span>}
              </Box>

              {it.kind === 'thinking' ? (
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                    <Typography variant="body2" sx={{ fontWeight: 500, color: 'text.primary' }}>
                      {it.title}
                    </Typography>
                    <StatusMarker status={it.status} />
                  </Box>
                  {it.detail && (
                    <Typography variant="caption" sx={{ display: 'block', color: 'text.secondary', whiteSpace: 'pre-wrap', lineHeight: 1.5, mt: 0.25 }}>
                      {it.detail}
                    </Typography>
                  )}
                </Box>
              ) : (
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                    <Chip
                      label={`${it.provider}.${it.action}`}
                      size="small"
                      sx={{ height: 20, fontSize: 11, fontFamily: 'monospace', bgcolor: alpha(theme.palette.primary.main, 0.1), color: theme.palette.primary.main }}
                    />
                    <StatusMarker status={it.status} />
                  </Box>
                  {it.label && (
                    <Typography variant="caption" sx={{ display: 'block', color: 'text.primary', fontWeight: 500, wordBreak: 'break-all', mt: 0.25 }}>
                      {it.label}
                    </Typography>
                  )}
                  {it.summary && (
                    <Typography variant="caption" sx={{ display: 'block', color: it.status === 'failed' ? 'error.main' : 'text.secondary', whiteSpace: 'pre-wrap', wordBreak: 'break-word', lineHeight: 1.5, mt: 0.25 }}>
                      {it.summary}
                    </Typography>
                  )}
                </Box>
              )}
            </Box>
          ))}
        </Box>
      </Collapse>
    </Paper>
  );
});

// ── History panel ─────────────────────────────────────────────────────────────

function HistoryPanel({
  onPick, onNew, currentId,
}: { onPick: (id: string) => void; onNew: () => void; currentId: string | null }) {
  const theme = useTheme();
  const sessions = useAgentStore((s) => s.sessions);
  const deleteSession = useAgentStore((s) => s.deleteSession);

  return (
    <Box
      sx={{
        width: 260, flexShrink: 0, height: '100%', display: 'flex', flexDirection: 'column',
        borderRight: `1px solid ${theme.palette.divider}`, pr: 1, mr: 1,
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 0.5, py: 1 }}>
        <HistoryRounded sx={{ fontSize: 18, color: theme.palette.text.secondary }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>History</Typography>
        <Tooltip title="New chat">
          <IconButton size="small" onClick={onNew} sx={{ ml: 'auto' }}>
            <AddRounded fontSize="small" />
          </IconButton>
        </Tooltip>
      </Box>
      <Divider />
      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', mt: 0.5 }}>
        {sessions.length === 0 && (
          <Typography variant="caption" color="text.disabled" sx={{ px: 1, py: 2, display: 'block' }}>
            No conversations yet.
          </Typography>
        )}
        {sessions.map((s) => {
          const active = s.id === currentId;
          return (
            <Box
              key={s.id}
              onClick={() => onPick(s.id)}
              sx={{
                display: 'flex', alignItems: 'center', gap: 1, px: 1, py: 0.85, mx: 0.25, my: 0.25,
                borderRadius: 1, cursor: 'pointer',
                bgcolor: active ? alpha(theme.palette.primary.main, 0.12) : 'transparent',
                '&:hover': { bgcolor: active ? alpha(theme.palette.primary.main, 0.16) : alpha(theme.palette.text.primary, 0.05) },
                '&:hover .del': { opacity: 1 },
              }}
            >
              <ChatBubbleOutlineRounded sx={{ fontSize: 15, color: active ? theme.palette.primary.main : theme.palette.text.disabled }} />
              <Box sx={{ minWidth: 0, flex: 1 }}>
                <Typography variant="body2" noWrap sx={{ fontWeight: active ? 600 : 400 }}>
                  {s.title || 'Untitled'}
                </Typography>
                <Typography variant="caption" color="text.disabled">{timeAgo(s.updatedAt)}</Typography>
              </Box>
              <IconButton
                className="del"
                size="small"
                onClick={(e) => { e.stopPropagation(); deleteSession(s.id); }}
                sx={{ opacity: 0, transition: 'opacity 0.15s' }}
              >
                <DeleteOutlineRounded sx={{ fontSize: 15 }} />
              </IconButton>
            </Box>
          );
        })}
      </Box>
    </Box>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function Agent() {
  const theme = useTheme();
  const { enqueueSnackbar } = useSnackbar();
  const bottomRef = useRef<HTMLDivElement>(null);

  const activeId = useAgentStore((s) => s.activeId);
  const newSession = useAgentStore((s) => s.newSession);
  const setActive = useAgentStore((s) => s.setActive);
  const saveMessages = useAgentStore((s) => s.saveMessages);

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [userId, setUserId] = useState('');
  const [confirm, setConfirm] = useState<PendingConfirmation | null>(null);
  const [historyOpen, setHistoryOpen] = useState(true);

  const pollRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const messagesRef = useRef<AgentMessage[]>([]);
  useEffect(() => { messagesRef.current = messages; }, [messages]);

  // Restore the active session's messages on first mount.
  useEffect(() => {
    if (activeId) {
      const s = useAgentStore.getState().sessions.find((x) => x.id === activeId);
      if (s) setMessages(s.messages);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Resolve the canonical user identity (prefer Google's user_id).
  useEffect(() => {
    getConnectionStatus()
      .then((res) => {
        type Conn = { provider: string; connected: boolean; user_id?: string };
        const connections: Conn[] = res.data?.connections || [];
        const google = connections.find((c) => c.provider === 'google' && c.user_id);
        const primary = google || connections.find((c) => c.user_id);
        if (primary?.user_id) setUserId(primary.user_id);
      })
      .catch(() => {
        const stored = localStorage.getItem('mcp_user_id');
        if (stored) setUserId(stored);
      });
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isSending]);

  const pollPending = useCallback(async () => {
    while (pollRef.current) {
      try {
        const pending = await getPending();
        if (pending.length > 0) setConfirm(pending[0]);
      } catch { /* ignore */ }
      await new Promise((r) => setTimeout(r, 1500));
    }
  }, []);

  const updateAssistant = useCallback((fn: (m: AgentMessage) => AgentMessage) => {
    setMessages((prev) => {
      const next = [...prev];
      for (let i = next.length - 1; i >= 0; i--) {
        if (next[i].role === 'assistant') { next[i] = fn(next[i]); break; }
      }
      return next;
    });
  }, []);

  // Batch streamed answer tokens: buffer them and flush once per animation frame
  // so rapid token deltas cause ~60fps re-renders instead of one per token.
  const deltaBuf = useRef('');
  const deltaRaf = useRef<number | null>(null);
  const flushDelta = useCallback(() => {
    deltaRaf.current = null;
    const chunk = deltaBuf.current;
    deltaBuf.current = '';
    if (chunk) updateAssistant((m) => ({ ...m, content: (m.content || '') + chunk }));
  }, [updateAssistant]);
  const cancelDelta = useCallback(() => {
    if (deltaRaf.current != null) { cancelAnimationFrame(deltaRaf.current); deltaRaf.current = null; }
    deltaBuf.current = '';
  }, []);

  const loadSession = useCallback((id: string) => {
    if (isSending) abortRef.current?.abort();
    const s = useAgentStore.getState().sessions.find((x) => x.id === id);
    setActive(id);
    setMessages(s ? s.messages : []);
  }, [isSending, setActive]);

  const newChat = useCallback(() => {
    if (isSending) abortRef.current?.abort();
    setActive(null);
    setMessages([]);
    setInput('');
  }, [isSending, setActive]);

  const handleSend = useCallback(
    async (override?: string) => {
      const text = (override || input).trim();
      if (!text || isSending) return;

      if (!override) setInput('');
      // Ensure there's a session to write into.
      const sessionId = useAgentStore.getState().activeId || newSession();

      // Recent turns for context (so clarify follow-ups stay coherent).
      const priorHistory = messagesRef.current
        .filter((m) => m.content)
        .map((m) => ({ role: m.role, content: m.content }))
        .slice(-6);

      setIsSending(true);
      setMessages((prev) => [
        ...prev,
        { role: 'user', content: text },
        { role: 'assistant', content: '', timeline: [], streaming: true },
      ]);

      pollRef.current = true;
      void pollPending();

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        await runAgentStream(
          { prompt: text, user_id: userId, document_ids: null, history: priorHistory },
          (event) => {
            switch (event.type) {
              case 'thinking':
                updateAssistant((m) => ({ ...m, timeline: mergeThinking(m.timeline ?? [], event.data) }));
                break;
              case 'action':
                updateAssistant((m) => ({ ...m, timeline: mergeAction(m.timeline ?? [], event.data) }));
                break;
              case 'clarify':
                updateAssistant((m) => ({ ...m, options: event.data.options }));
                break;
              case 'answer_delta':
                deltaBuf.current += event.data;
                if (deltaRaf.current == null) deltaRaf.current = requestAnimationFrame(flushDelta);
                break;
              case 'answer':
                cancelDelta();   // discard any buffered tail; this is the canonical full text
                updateAssistant((m) => ({ ...m, content: event.data }));
                break;
              case 'done':
                updateAssistant((m) => ({ ...m, streaming: false, achieved: event.data.achieved }));
                break;
              case 'error':
                updateAssistant((m) => ({ ...m, streaming: false, error: event.data }));
                break;
              default: break;
            }
          },
          controller.signal,
        );
      } catch (err: unknown) {
        const aborted = err instanceof DOMException && err.name === 'AbortError';
        if (aborted) {
          updateAssistant((m) => ({
            ...m, streaming: false,
            content: m.content || '_Stopped._',
          }));
        } else {
          const msg = err instanceof Error ? err.message : 'Unknown error';
          enqueueSnackbar(`Error: ${msg}`, { variant: 'error' });
          updateAssistant((m) => ({ ...m, streaming: false, error: msg }));
        }
      } finally {
        cancelDelta();   // drop any pending token flush
        pollRef.current = false;
        setConfirm(null);
        setIsSending(false);
        abortRef.current = null;
        // Persist the completed turn to history.
        saveMessages(sessionId, messagesRef.current);
      }
    },
    [input, isSending, userId, enqueueSnackbar, pollPending, updateAssistant, newSession, saveMessages, flushDelta, cancelDelta],
  );

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const handleConfirm = useCallback(async () => {
    if (!confirm) return;
    const id = confirm.execution_id;
    setConfirm(null);
    try { await confirmPending(id); }
    catch (err: unknown) { enqueueSnackbar(err instanceof Error ? err.message : 'Confirm failed', { variant: 'error' }); }
  }, [confirm, enqueueSnackbar]);

  const handleCancel = useCallback(async () => {
    if (!confirm) return;
    const id = confirm.execution_id;
    setConfirm(null);
    try { await cancelPending(id); } catch { /* best effort */ }
  }, [confirm]);

  const paramSummary = (params: Record<string, unknown>) =>
    Object.entries(params).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('\n');

  return (
    <Box sx={{ display: 'flex', height: '100%', minHeight: 0 }}>
      {historyOpen && (
        <HistoryPanel onPick={loadSession} onNew={newChat} currentId={activeId} />
      )}

      <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, flex: 1 }}>
        {/* Header */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 0.5, pb: 1.5 }}>
          <Tooltip title={historyOpen ? 'Hide history' : 'Show history'}>
            <IconButton size="small" onClick={() => setHistoryOpen((o) => !o)}>
              <HistoryRounded fontSize="small" />
            </IconButton>
          </Tooltip>
          <BoltRounded sx={{ color: theme.palette.primary.main }} />
          <Box>
            <Typography variant="h6">Agent</Typography>
            <Typography variant="body2" color="text.secondary">
              Give it a goal — it thinks, acts on your tools, checks the result, and keeps going
              until it's done. Watch every step live.
            </Typography>
          </Box>
          {userId && <Chip label={userId} size="small" sx={{ ml: 'auto' }} variant="outlined" />}
        </Box>

        {/* Messages */}
        <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', px: 0.5 }}>
          {messages.length === 0 && (
            <Box sx={{ mt: 4, display: 'flex', flexDirection: 'column', gap: 1, alignItems: 'flex-start' }}>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 0.5 }}>Try:</Typography>
              {EXAMPLES.map((ex) => (
                <Chip key={ex} label={ex} onClick={() => handleSend(ex)} variant="outlined"
                  sx={{ cursor: 'pointer', height: 'auto', py: 0.5, '& .MuiChip-label': { whiteSpace: 'normal' } }} />
              ))}
            </Box>
          )}

          {messages.map((m, i) => (
            <Box key={i} sx={{ mb: 2 }}>
              {m.role === 'user' ? (
                <Paper sx={{ p: 1.25, bgcolor: 'background.default', display: 'inline-block', maxWidth: '85%' }}>
                  <Typography variant="body2" sx={{ color: 'text.primary' }}>{m.content}</Typography>
                </Paper>
              ) : (
                <Box>
                  {m.timeline && m.timeline.length > 0 && (
                    <ThinkingTimeline items={m.timeline} streaming={m.streaming} />
                  )}
                  {m.content && (
                    <Box sx={{ mt: m.timeline && m.timeline.length ? 1.25 : 0 }}>
                      <MarkdownRenderer content={m.content} />
                    </Box>
                  )}

                  {/* Clarify options — click to answer the agent's question */}
                  {m.options && m.options.length > 0 && (
                    <Box sx={{ mt: 1, display: 'flex', flexWrap: 'wrap', gap: 0.75 }}>
                      {m.options.map((opt) => (
                        <Chip
                          key={opt}
                          label={opt}
                          onClick={() => handleSend(opt)}
                          variant="outlined"
                          color="primary"
                          disabled={isSending}
                          sx={{ cursor: 'pointer', height: 'auto', py: 0.5, '& .MuiChip-label': { whiteSpace: 'normal' } }}
                        />
                      ))}
                    </Box>
                  )}
                  {!m.content && (!m.timeline || m.timeline.length === 0) && m.streaming && (
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.5 }}>
                      <CircularProgress size={14} />
                      <Typography variant="body2" color="text.secondary">Starting…</Typography>
                    </Box>
                  )}
                  {m.error && (
                    <Typography variant="body2" color="warning.main" sx={{ mt: 0.5 }}>{m.error}</Typography>
                  )}
                </Box>
              )}
            </Box>
          ))}
          <div ref={bottomRef} />
        </Box>

        {/* Composer */}
        <Box sx={{ pt: 1.5, display: 'flex', gap: 1 }}>
          <TextField
            fullWidth size="small" placeholder="Give the agent a goal…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void handleSend(); }
            }}
            disabled={isSending}
          />
          {isSending ? (
            <Tooltip title="Stop">
              <IconButton color="error" onClick={handleStop}><StopRounded /></IconButton>
            </Tooltip>
          ) : (
            <IconButton color="primary" onClick={() => void handleSend()} disabled={!input.trim()}>
              <SendRounded />
            </IconButton>
          )}
        </Box>
      </Box>

      {/* Confirmation modal — only when god-mode (MCP_AUTO_CONFIRM) is OFF */}
      <ConfirmDialog
        open={!!confirm}
        severity="warning"
        title="Confirm action"
        message={confirm ? `${confirm.description}\n\n${paramSummary(confirm.params)}` : ''}
        confirmLabel="Confirm & run"
        cancelLabel="Cancel"
        onConfirm={() => void handleConfirm()}
        onCancel={() => void handleCancel()}
      />
    </Box>
  );
}
