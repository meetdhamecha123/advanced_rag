/**
 * Agent — unified surface for POST /agent/run.
 *
 * One prompt flows: plan -> RAG answer (+ citations) -> optional MCP action.
 * Destructive actions pause server-side; this page polls /mcp/pending, shows a
 * confirmation modal, and resolves it via /mcp/confirm | /mcp/cancel, which
 * unblocks the original /agent/run request.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Box, Paper, Typography, TextField, IconButton, Chip, Divider, CircularProgress,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { SendRounded, BoltRounded, CheckCircleRounded } from '@mui/icons-material';
import { useSnackbar } from 'notistack';

import MarkdownRenderer from '@/components/common/MarkdownRenderer';
import CitationCard from '@/components/chat/CitationCard';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import { getConnectionStatus } from '@/api/integrations';
import {
  runAgent, getPending, confirmPending, cancelPending,
  type AgentRunResponse, type PendingConfirmation,
} from '@/api/agent';

interface AgentMessage {
  role: 'user' | 'assistant';
  content: string;
  result?: AgentRunResponse;
}

const EXAMPLES = [
  'Summarize the latest report and email it to finance@acme.com',
  'What were the key risks mentioned in the contract?',
  'Find the Q1 numbers and post a summary to #finance on Slack',
];

export default function Agent() {
  const theme = useTheme();
  const { enqueueSnackbar } = useSnackbar();
  const bottomRef = useRef<HTMLDivElement>(null);

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [userId, setUserId] = useState('');
  const [confirm, setConfirm] = useState<PendingConfirmation | null>(null);

  const pollRef = useRef(false);

  // Resolve the connected account email (used for action steps).
  useEffect(() => {
    getConnectionStatus()
      .then((res) => {
        const connections = res.data?.connections || [];
        const hit = connections.find(
          (c: { provider: string; connected: boolean; email?: string }) =>
            c.connected && c.email,
        );
        if (hit?.email) setUserId(hit.email);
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
      } catch {
        /* ignore transient poll errors */
      }
      await new Promise((r) => setTimeout(r, 1500));
    }
  }, []);

  const handleSend = useCallback(
    async (override?: string) => {
      const text = (override || input).trim();
      if (!text || isSending) return;

      if (!override) setInput('');
      setIsSending(true);
      setMessages((prev) => [...prev, { role: 'user', content: text }]);

      // Start polling for confirmation prompts while the request is in flight.
      pollRef.current = true;
      void pollPending();

      try {
        const result = await runAgent({
          prompt: text,
          user_id: userId,
          document_ids: null,
        });
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', content: result.answer || '', result },
        ]);
        if (result.error) enqueueSnackbar(result.error, { variant: 'warning' });
      } catch (err: unknown) {
        const msg = err instanceof Error ? err.message : 'Unknown error';
        enqueueSnackbar(`Error: ${msg}`, { variant: 'error' });
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', content: `Error: ${msg}` },
        ]);
      } finally {
        pollRef.current = false;
        setConfirm(null);
        setIsSending(false);
      }
    },
    [input, isSending, userId, enqueueSnackbar, pollPending],
  );

  const handleConfirm = useCallback(async () => {
    if (!confirm) return;
    const id = confirm.execution_id;
    setConfirm(null);
    try {
      await confirmPending(id);
    } catch (err: unknown) {
      enqueueSnackbar(
        err instanceof Error ? err.message : 'Confirm failed',
        { variant: 'error' },
      );
    }
  }, [confirm, enqueueSnackbar]);

  const handleCancel = useCallback(async () => {
    if (!confirm) return;
    const id = confirm.execution_id;
    setConfirm(null);
    try {
      await cancelPending(id);
    } catch {
      /* best effort */
    }
  }, [confirm]);

  const paramSummary = (params: Record<string, unknown>) =>
    Object.entries(params)
      .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
      .join('\n');

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 0.5, pb: 1.5 }}>
        <BoltRounded sx={{ color: theme.palette.primary.main }} />
        <Box>
          <Typography variant="h6">Agent</Typography>
          <Typography variant="body2" color="text.secondary">
            Ask a question and, in the same breath, act on it — answers are grounded in your
            documents; actions require your confirmation.
          </Typography>
        </Box>
        {userId && (
          <Chip
            label={userId}
            size="small"
            sx={{ ml: 'auto' }}
            variant="outlined"
          />
        )}
      </Box>

      {/* Messages */}
      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', px: 0.5 }}>
        {messages.length === 0 && (
          <Box sx={{ mt: 4, display: 'flex', flexDirection: 'column', gap: 1, alignItems: 'flex-start' }}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 0.5 }}>
              Try:
            </Typography>
            {EXAMPLES.map((ex) => (
              <Chip
                key={ex}
                label={ex}
                onClick={() => handleSend(ex)}
                variant="outlined"
                sx={{ cursor: 'pointer', height: 'auto', py: 0.5, '& .MuiChip-label': { whiteSpace: 'normal' } }}
              />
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
                {m.content && <MarkdownRenderer content={m.content} />}

                {/* Citations */}
                {m.result?.citations && m.result.citations.length > 0 && (
                  <Box sx={{ mt: 1, display: 'flex', flexDirection: 'column', gap: 0.75 }}>
                    <Typography variant="caption" color="text.secondary">Sources</Typography>
                    {m.result.citations.map((c, idx) => (
                      <CitationCard key={idx} citation={c} index={idx} />
                    ))}
                  </Box>
                )}

                {/* Action / workflow status */}
                {m.result?.workflow && (
                  <Paper sx={{ mt: 1, p: 1.25 }}>
                    <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
                      Actions · {m.result.workflow.status}
                    </Typography>
                    <Divider sx={{ mb: 0.75 }} />
                    {m.result.workflow.steps.map((s) => (
                      <Box key={s.index} sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.25 }}>
                        <CheckCircleRounded
                          sx={{
                            fontSize: 16,
                            color:
                              s.status === 'completed' ? theme.palette.success.main
                              : s.status === 'failed' ? theme.palette.error.main
                              : s.status === 'skipped' ? theme.palette.text.disabled
                              : theme.palette.warning.main,
                          }}
                        />
                        <Typography variant="body2">
                          {s.provider}.{s.action}
                        </Typography>
                        <Chip label={s.status} size="small" variant="outlined" sx={{ ml: 'auto' }} />
                      </Box>
                    ))}
                  </Paper>
                )}

                {/* Planned-but-not-run (e.g. missing connection) */}
                {m.result?.error && (
                  <Typography variant="body2" color="warning.main" sx={{ mt: 0.5 }}>
                    {m.result.error}
                  </Typography>
                )}
              </Box>
            )}
          </Box>
        ))}

        {isSending && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1 }}>
            <CircularProgress size={16} />
            <Typography variant="body2" color="text.secondary">
              {confirm ? 'Waiting for your confirmation…' : 'Thinking…'}
            </Typography>
          </Box>
        )}
        <div ref={bottomRef} />
      </Box>

      {/* Composer */}
      <Box sx={{ pt: 1.5, display: 'flex', gap: 1 }}>
        <TextField
          fullWidth
          size="small"
          placeholder="Ask a question, or ask to retrieve and act…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void handleSend();
            }
          }}
          disabled={isSending}
        />
        <IconButton
          color="primary"
          onClick={() => void handleSend()}
          disabled={isSending || !input.trim()}
        >
          <SendRounded />
        </IconButton>
      </Box>

      {/* Confirmation modal for destructive MCP steps */}
      <ConfirmDialog
        open={!!confirm}
        severity="warning"
        title="Confirm action"
        message={
          confirm
            ? `${confirm.description}\n\n${paramSummary(confirm.params)}`
            : ''
        }
        confirmLabel="Confirm & run"
        cancelLabel="Cancel"
        onConfirm={() => void handleConfirm()}
        onCancel={() => void handleCancel()}
      />
    </Box>
  );
}
