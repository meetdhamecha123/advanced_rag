/**
 * MCPChat — Natural language chat for Gmail, Drive, Docs, Sheets, Slack.
 *
 * Users type messages like "Show my latest emails" and the AI detects intent,
 * executes the MCP action, and returns formatted results.
 *
 * Features:
 *   - Provider indicator chips on AI messages
 *   - Confirmation dialog for destructive actions
 *   - Rich result rendering (emails, files, tables, slack)
 *   - Conversation history for multi-turn context
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import {
  Box,
  Typography,
  TextField,
  IconButton,
  Avatar,
  Chip,
  alpha,
  CircularProgress,
  Tooltip,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Button,
  Paper,
  Divider,
  Fade,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Send,
  SmartToy,
  Person,
  Email,
  CloudQueue,
  Description,
  TableChart,
  Tag,
  Warning,
  CheckCircle,
  Cancel,
  Bolt,
  ContentCopy,
  AccessTime,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';
import { sendMCPChat, confirmMCPAction } from '@/api/mcp_chat';
import { getConnectionStatus } from '@/api/integrations';
import type { MCPChatMessage, MCPChatApiResponse } from '@/api/mcp_chat';

// ── Provider Config ─────────────────────────────────────────────────────────

const PROVIDER_CONFIG: Record<string, { icon: React.ReactNode; color: string; label: string }> = {
  gmail:  { icon: <Email sx={{ fontSize: 14 }} />,       color: '#EA4335', label: 'Gmail' },
  drive:  { icon: <CloudQueue sx={{ fontSize: 14 }} />,  color: '#4285F4', label: 'Drive' },
  docs:   { icon: <Description sx={{ fontSize: 14 }} />, color: '#4285F4', label: 'Docs' },
  sheets: { icon: <TableChart sx={{ fontSize: 14 }} />,  color: '#0F9D58', label: 'Sheets' },
  slack:  { icon: <Tag sx={{ fontSize: 14 }} />,         color: '#E01E5A', label: 'Slack' },
};

const SAFETY_COLORS: Record<string, string> = {
  read_only: '#4CAF50',
  write_safe: '#FF9800',
  write_destructive: '#f44336',
  irreversible: '#9C27B0',
  confirmed: '#4CAF50',
};

// ── Welcome Suggestions ─────────────────────────────────────────────────────

const SUGGESTIONS = [
  { text: 'Show my latest 5 emails', icon: <Email />, provider: 'gmail' },
  { text: 'Search Drive for project files', icon: <CloudQueue />, provider: 'drive' },
  { text: 'Read Sheet1 A1:D10 from my spreadsheet', icon: <TableChart />, provider: 'sheets' },
  { text: 'List my Slack channels', icon: <Tag />, provider: 'slack' },
];

// ── Main Component ──────────────────────────────────────────────────────────

export default function MCPChat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const bottomRef = useRef<HTMLDivElement>(null);

  const [messages, setMessages] = useState<MCPChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [userId, setUserId] = useState('');

  // Fetch connected user email on mount
  useEffect(() => {
    getConnectionStatus()
      .then((res) => {
        const connections = res.data?.connections || [];
        const google = connections.find(
          (c: { provider: string; connected: boolean }) => c.provider === 'google' && c.connected,
        );
        if (google?.email) {
          setUserId(google.email);
        }
        // Also check slack
        const slack = connections.find(
          (c: { provider: string; connected: boolean }) => c.provider === 'slack' && c.connected,
        );
        if (!google?.email && slack?.email) {
          setUserId(slack.email);
        }
      })
      .catch(() => {
        // Fallback — try localStorage
        const stored = localStorage.getItem('mcp_user_id');
        if (stored) setUserId(stored);
      });
  }, []);

  // Confirmation dialog state
  const [confirmDialog, setConfirmDialog] = useState<{
    open: boolean;
    provider: string;
    action: string;
    params: Record<string, unknown>;
    executionId: string;
    description: string;
    safety: string;
  } | null>(null);

  // Auto-scroll to bottom
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // ── Send Message ────────────────────────────────────────────────────────

  const handleSend = useCallback(async (overrideMessage?: string) => {
    const text = (overrideMessage || input).trim();
    if (!text || isSending) return;

    if (!overrideMessage) setInput('');
    setIsSending(true);

    // Add user message to chat
    const userMsg: MCPChatMessage = { role: 'user', content: text };
    setMessages((prev) => [...prev, userMsg]);

    try {
      // Build history for context
      const history = messages.slice(-6).map((m) => ({
        role: m.role,
        content: m.content,
      }));

      const response: MCPChatApiResponse = await sendMCPChat(
        text,
        userId,
        history,
      );

      // Check if confirmation is needed
      if (response.requires_confirmation && response.provider && response.action) {
        setConfirmDialog({
          open: true,
          provider: response.provider,
          action: response.action,
          params: (response.raw_data as Record<string, unknown>) || {},
          executionId: response.execution_id || '',
          description: response.reply,
          safety: response.safety || 'write_destructive',
        });
      }

      // Add assistant message
      const assistantMsg: MCPChatMessage = {
        role: 'assistant',
        content: response.reply,
        provider: response.provider,
        action: response.action,
        rawData: response.raw_data,
        safety: response.safety,
        requiresConfirmation: response.requires_confirmation,
        executionId: response.execution_id,
        elapsedMs: response.elapsed_ms,
      };
      setMessages((prev) => [...prev, assistantMsg]);

    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : 'Unknown error';
      enqueueSnackbar(`Error: ${errorMsg}`, { variant: 'error' });
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: `❌ Error: ${errorMsg}` },
      ]);
    } finally {
      setIsSending(false);
    }
  }, [input, isSending, messages, enqueueSnackbar]);

  // ── Confirm Destructive Action ──────────────────────────────────────────

  const handleConfirm = useCallback(async () => {
    if (!confirmDialog) return;

    setConfirmDialog(null);
    setIsSending(true);

    try {
      const response = await confirmMCPAction({
        provider: confirmDialog.provider,
        action: confirmDialog.action,
        params: confirmDialog.params,
        user_id: userId,
      });

      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: response.reply,
          provider: response.provider,
          action: response.action,
          safety: 'confirmed',
          elapsedMs: response.elapsed_ms,
        },
      ]);
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : 'Failed to execute';
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: `❌ Confirmation failed: ${errorMsg}` },
      ]);
    } finally {
      setIsSending(false);
    }
  }, [confirmDialog, userId]);

  const handleCancel = useCallback(() => {
    setConfirmDialog(null);
    setMessages((prev) => [
      ...prev,
      { role: 'assistant', content: '🚫 Action cancelled by user.' },
    ]);
  }, []);

  // ── Copy message content ────────────────────────────────────────────────

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    enqueueSnackbar('Copied to clipboard', { variant: 'success' });
  };

  // ── Render ──────────────────────────────────────────────────────────────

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
      {/* ── Header ──────────────────────────────────────────────────────── */}
      <Box
        sx={{
          px: 2.5,
          py: 1.5,
          borderBottom: `1px solid ${theme.palette.divider}`,
          bgcolor: isDark ? alpha('#fff', 0.015) : alpha(theme.palette.primary.main, 0.015),
          display: 'flex',
          alignItems: 'center',
          gap: 1.5,
        }}
      >
        <Bolt sx={{ fontSize: 20, color: theme.palette.primary.main }} />
        <Box>
          <Typography sx={{ fontSize: '0.85rem', fontWeight: 700, letterSpacing: '-0.01em' }}>
            Integration Chat
          </Typography>
          <Typography sx={{ fontSize: '0.68rem', color: theme.palette.text.secondary }}>
            Talk to Gmail, Drive, Docs, Sheets & Slack in natural language
          </Typography>
        </Box>
        <Box sx={{ flex: 1 }} />
        {/* Provider badges */}
        <Box sx={{ display: 'flex', gap: 0.5 }}>
          {Object.entries(PROVIDER_CONFIG).map(([key, cfg]) => (
            <Chip
              key={key}
              icon={cfg.icon as React.ReactElement}
              label={cfg.label}
              size="small"
              sx={{
                height: 22,
                fontSize: '0.62rem',
                fontWeight: 600,
                bgcolor: alpha(cfg.color, 0.1),
                color: cfg.color,
                border: `1px solid ${alpha(cfg.color, 0.2)}`,
                '& .MuiChip-icon': { color: cfg.color, fontSize: 12, ml: 0.5 },
              }}
            />
          ))}
        </Box>
      </Box>

      {/* ── Messages Area ───────────────────────────────────────────────── */}
      <Box sx={{ flexGrow: 1, overflow: 'auto', px: 3, py: 3 }}>
        {messages.length === 0 ? (
          /* Welcome screen */
          <Box
            sx={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              height: '100%',
              gap: 3,
            }}
          >
            <Box sx={{ textAlign: 'center' }}>
              <Bolt sx={{ fontSize: 48, color: alpha(theme.palette.primary.main, 0.3), mb: 1 }} />
              <Typography
                variant="h5"
                sx={{ fontWeight: 700, color: theme.palette.text.primary, mb: 0.5 }}
              >
                Integration Chat
              </Typography>
              <Typography
                sx={{ fontSize: '0.85rem', color: theme.palette.text.secondary, maxWidth: 420 }}
              >
                Ask anything about your connected accounts. I can read emails, search files,
                query spreadsheets, and interact with Slack.
              </Typography>
            </Box>

            {/* Suggestion chips */}
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center', maxWidth: 600 }}>
              {SUGGESTIONS.map((s, i) => {
                const cfg = PROVIDER_CONFIG[s.provider];
                return (
                  <Chip
                    key={i}
                    icon={s.icon as React.ReactElement}
                    label={s.text}
                    onClick={() => handleSend(s.text)}
                    sx={{
                      height: 36,
                      fontSize: '0.78rem',
                      fontWeight: 500,
                      bgcolor: isDark ? alpha('#fff', 0.04) : alpha(cfg?.color || '#666', 0.06),
                      border: `1px solid ${alpha(cfg?.color || '#666', 0.15)}`,
                      cursor: 'pointer',
                      transition: 'all 0.2s',
                      '&:hover': {
                        bgcolor: alpha(cfg?.color || '#666', 0.12),
                        transform: 'translateY(-1px)',
                        boxShadow: `0 4px 12px ${alpha(cfg?.color || '#666', 0.2)}`,
                      },
                      '& .MuiChip-icon': { color: cfg?.color || '#666' },
                    }}
                  />
                );
              })}
            </Box>
          </Box>
        ) : (
          /* Message thread */
          <>
            {messages.map((msg, i) => (
              <Fade in key={i} timeout={300}>
                <Box
                  sx={{
                    display: 'flex',
                    gap: 1.5,
                    mb: 2.5,
                    alignItems: 'flex-start',
                    flexDirection: msg.role === 'user' ? 'row-reverse' : 'row',
                  }}
                >
                  {/* Avatar */}
                  <Avatar
                    sx={{
                      width: 32,
                      height: 32,
                      flexShrink: 0,
                      bgcolor: msg.role === 'user'
                        ? alpha(theme.palette.primary.main, 0.15)
                        : msg.provider && PROVIDER_CONFIG[msg.provider]
                          ? alpha(PROVIDER_CONFIG[msg.provider].color, 0.15)
                          : alpha(theme.palette.secondary.main, 0.15),
                    }}
                  >
                    {msg.role === 'user' ? (
                      <Person sx={{ fontSize: 16, color: theme.palette.primary.main }} />
                    ) : (
                      <SmartToy
                        sx={{
                          fontSize: 16,
                          color: msg.provider && PROVIDER_CONFIG[msg.provider]
                            ? PROVIDER_CONFIG[msg.provider].color
                            : theme.palette.secondary.main,
                        }}
                      />
                    )}
                  </Avatar>

                  {/* Message bubble */}
                  <Paper
                    elevation={0}
                    sx={{
                      maxWidth: '75%',
                      p: 2,
                      borderRadius: msg.role === 'user'
                        ? '16px 4px 16px 16px'
                        : '4px 16px 16px 16px',
                      bgcolor: msg.role === 'user'
                        ? alpha(theme.palette.primary.main, isDark ? 0.15 : 0.08)
                        : isDark ? alpha('#fff', 0.04) : alpha('#f5f5f5', 0.8),
                      border: `1px solid ${
                        msg.role === 'user'
                          ? alpha(theme.palette.primary.main, 0.2)
                          : theme.palette.divider
                      }`,
                    }}
                  >
                    {/* Provider + Action chip */}
                    {msg.role === 'assistant' && msg.provider && PROVIDER_CONFIG[msg.provider] && (
                      <Box sx={{ display: 'flex', gap: 0.75, mb: 1, alignItems: 'center' }}>
                        <Chip
                          icon={PROVIDER_CONFIG[msg.provider].icon as React.ReactElement}
                          label={`${PROVIDER_CONFIG[msg.provider].label}${msg.action ? ` · ${msg.action}` : ''}`}
                          size="small"
                          sx={{
                            height: 20,
                            fontSize: '0.6rem',
                            fontWeight: 700,
                            bgcolor: alpha(PROVIDER_CONFIG[msg.provider].color, 0.1),
                            color: PROVIDER_CONFIG[msg.provider].color,
                            '& .MuiChip-icon': {
                              color: PROVIDER_CONFIG[msg.provider].color,
                              fontSize: 11,
                            },
                          }}
                        />
                        {msg.safety && (
                          <Chip
                            label={msg.safety.replace(/_/g, ' ')}
                            size="small"
                            sx={{
                              height: 18,
                              fontSize: '0.55rem',
                              fontWeight: 600,
                              bgcolor: alpha(SAFETY_COLORS[msg.safety] || '#666', 0.1),
                              color: SAFETY_COLORS[msg.safety] || '#666',
                            }}
                          />
                        )}
                        {msg.elapsedMs !== undefined && msg.elapsedMs > 0 && (
                          <Typography
                            sx={{
                              fontSize: '0.55rem',
                              color: theme.palette.text.disabled,
                              display: 'flex',
                              alignItems: 'center',
                              gap: 0.3,
                            }}
                          >
                            <AccessTime sx={{ fontSize: 10 }} />
                            {msg.elapsedMs < 1000
                              ? `${Math.round(msg.elapsedMs)}ms`
                              : `${(msg.elapsedMs / 1000).toFixed(1)}s`}
                          </Typography>
                        )}
                      </Box>
                    )}

                    {/* Message content */}
                    <Typography
                      sx={{
                        fontSize: '0.84rem',
                        lineHeight: 1.7,
                        color: theme.palette.text.primary,
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                        '& strong': { fontWeight: 700 },
                        '& code': {
                          px: 0.5,
                          py: 0.2,
                          borderRadius: 0.5,
                          bgcolor: alpha(theme.palette.primary.main, 0.08),
                          fontSize: '0.78rem',
                          fontFamily: 'monospace',
                        },
                      }}
                      dangerouslySetInnerHTML={{
                        __html: formatMarkdown(msg.content),
                      }}
                    />

                    {/* Copy button */}
                    {msg.role === 'assistant' && msg.content.length > 50 && (
                      <Box sx={{ mt: 1, display: 'flex', justifyContent: 'flex-end' }}>
                        <Tooltip title="Copy">
                          <IconButton
                            size="small"
                            onClick={() => copyToClipboard(msg.content)}
                            sx={{ opacity: 0.4, '&:hover': { opacity: 1 } }}
                          >
                            <ContentCopy sx={{ fontSize: 14 }} />
                          </IconButton>
                        </Tooltip>
                      </Box>
                    )}
                  </Paper>
                </Box>
              </Fade>
            ))}

            {/* Sending indicator */}
            {isSending && (
              <Box sx={{ display: 'flex', gap: 1.5, mb: 2.5, alignItems: 'flex-start' }}>
                <Avatar
                  sx={{
                    width: 32,
                    height: 32,
                    bgcolor: alpha(theme.palette.secondary.main, 0.15),
                  }}
                >
                  <SmartToy sx={{ fontSize: 16, color: theme.palette.secondary.main }} />
                </Avatar>
                <Paper
                  elevation={0}
                  sx={{
                    p: 2,
                    borderRadius: '4px 16px 16px 16px',
                    bgcolor: isDark ? alpha('#fff', 0.04) : alpha('#f5f5f5', 0.8),
                    border: `1px solid ${theme.palette.divider}`,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 1.5,
                  }}
                >
                  <CircularProgress size={16} thickness={4} />
                  <Box>
                    <Typography sx={{ fontSize: '0.82rem', fontWeight: 600 }}>
                      Processing your request…
                    </Typography>
                    <Typography sx={{ fontSize: '0.68rem', color: theme.palette.text.secondary }}>
                      Detecting intent → Executing action → Formatting response
                    </Typography>
                  </Box>
                </Paper>
              </Box>
            )}
          </>
        )}
        <div ref={bottomRef} />
      </Box>

      {/* ── Input Bar ───────────────────────────────────────────────────── */}
      <Box
        sx={{
          p: 2,
          flexShrink: 0,
          borderTop: `1px solid ${theme.palette.divider}`,
          bgcolor: isDark ? alpha('#fff', 0.02) : alpha(theme.palette.primary.main, 0.01),
        }}
      >
        <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'flex-end' }}>
          <TextField
            fullWidth
            size="small"
            placeholder={
              isSending
                ? 'AI is processing…'
                : 'Ask about emails, files, spreadsheets, or Slack…'
            }
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                if (!isSending && input.trim()) handleSend();
              }
            }}
            multiline
            maxRows={4}
            disabled={isSending}
            sx={{
              '& .MuiOutlinedInput-root': {
                borderRadius: 2,
                fontSize: '0.9rem',
              },
            }}
          />
          <Tooltip title="Send (Enter)">
            <span>
              <IconButton
                onClick={() => handleSend()}
                disabled={!input.trim() || isSending}
                sx={{
                  width: 44,
                  height: 44,
                  flexShrink: 0,
                  background: `linear-gradient(135deg, ${theme.palette.primary.main}, ${theme.palette.primary.dark})`,
                  color: '#fff',
                  '&:hover': {
                    background: `linear-gradient(135deg, ${theme.palette.primary.dark}, ${theme.palette.primary.dark})`,
                    transform: 'scale(1.05)',
                  },
                  '&.Mui-disabled': {
                    background: theme.palette.action.disabledBackground,
                    color: theme.palette.action.disabled,
                  },
                  boxShadow: `0 4px 14px ${alpha(theme.palette.primary.main, 0.4)}`,
                  transition: 'all 0.2s',
                }}
              >
                <Send fontSize="small" />
              </IconButton>
            </span>
          </Tooltip>
        </Box>
      </Box>

      {/* ── Confirmation Dialog ──────────────────────────────────────────── */}
      <Dialog
        open={Boolean(confirmDialog?.open)}
        onClose={handleCancel}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            bgcolor: isDark ? '#0D1117' : '#fff',
            border: `1px solid ${alpha('#f44336', 0.3)}`,
            borderRadius: 3,
          },
        }}
      >
        <DialogTitle
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1.5,
            pb: 1,
          }}
        >
          <Warning sx={{ color: '#f44336', fontSize: 24 }} />
          <Typography sx={{ fontWeight: 700, fontSize: '1rem' }}>
            Confirmation Required
          </Typography>
        </DialogTitle>
        <Divider />
        <DialogContent sx={{ py: 2.5 }}>
          {confirmDialog && (
            <>
              <Box sx={{ display: 'flex', gap: 1, mb: 2 }}>
                {confirmDialog.provider && PROVIDER_CONFIG[confirmDialog.provider] && (
                  <Chip
                    icon={PROVIDER_CONFIG[confirmDialog.provider].icon as React.ReactElement}
                    label={PROVIDER_CONFIG[confirmDialog.provider].label}
                    size="small"
                    sx={{
                      bgcolor: alpha(PROVIDER_CONFIG[confirmDialog.provider].color, 0.1),
                      color: PROVIDER_CONFIG[confirmDialog.provider].color,
                      fontWeight: 700,
                    }}
                  />
                )}
                <Chip
                  label={confirmDialog.safety.replace(/_/g, ' ').toUpperCase()}
                  size="small"
                  sx={{
                    bgcolor: alpha('#f44336', 0.1),
                    color: '#f44336',
                    fontWeight: 700,
                    fontSize: '0.65rem',
                  }}
                />
              </Box>
              <Typography sx={{ fontSize: '0.85rem', mb: 2 }}>
                <strong>Action:</strong> <code>{confirmDialog.provider}.{confirmDialog.action}</code>
              </Typography>
              <Paper
                sx={{
                  p: 1.5,
                  bgcolor: isDark ? alpha('#fff', 0.03) : alpha('#000', 0.02),
                  borderRadius: 1,
                  fontSize: '0.78rem',
                  fontFamily: 'monospace',
                  overflow: 'auto',
                  maxHeight: 200,
                }}
              >
                <pre style={{ margin: 0 }}>
                  {JSON.stringify(confirmDialog.params, null, 2)}
                </pre>
              </Paper>
            </>
          )}
        </DialogContent>
        <Divider />
        <DialogActions sx={{ p: 2, gap: 1 }}>
          <Button
            onClick={handleCancel}
            startIcon={<Cancel />}
            variant="outlined"
            color="inherit"
            sx={{ borderRadius: 2, textTransform: 'none', fontWeight: 600 }}
          >
            Cancel
          </Button>
          <Button
            onClick={handleConfirm}
            startIcon={<CheckCircle />}
            variant="contained"
            color="error"
            sx={{
              borderRadius: 2,
              textTransform: 'none',
              fontWeight: 700,
              boxShadow: `0 4px 14px ${alpha('#f44336', 0.4)}`,
            }}
          >
            Confirm & Execute
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}

// ── Simple Markdown-to-HTML formatter ───────────────────────────────────────

function formatMarkdown(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\n/g, '<br/>');
}
