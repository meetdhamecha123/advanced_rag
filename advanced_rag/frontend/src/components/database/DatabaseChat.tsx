/**
 * DatabaseChat — Premium AI chat panel.
 * Perplexity/Claude-inspired: compact input bar, markdown rendering,
 * animated thinking steps, SQL blocks, result tables.
 */

import { useState, useRef, useEffect, useCallback } from 'react';
import {
  Box, Typography, alpha, CircularProgress, Chip,
  IconButton, Tooltip, Collapse,
} from '@mui/material';
import {
  ArrowUp, Bot, RotateCcw, ChevronDown, ChevronUp,
  Copy, Trash2, Sparkles,
} from 'lucide-react';
import { useTheme } from '@mui/material/styles';
import { useDatabaseStore, type ChatMessage, type ThinkingStep } from '@/stores/useDatabaseStore';
import { databaseApi } from '@/api/database';
import { useSnackbar } from 'notistack';

// ── Inline Markdown ──────────────────────────────────────────────────────────
function MD({ text }: { text: string }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const inline = (s: string, k: number) => {
    const parts: React.ReactNode[] = [];
    const re = /(`[^`]+`)|(\*\*([^*]+)\*\*)|(\*([^*]+)\*)/g;
    let last = 0, ki = 0, m;
    while ((m = re.exec(s)) !== null) {
      if (m.index > last) parts.push(<span key={ki++}>{s.slice(last, m.index)}</span>);
      if (m[1]) parts.push(
        <Box key={ki++} component="code" sx={{
          fontFamily: 'monospace', fontSize: '0.85em',
          bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.07)',
          px: 0.5, py: 0.1, borderRadius: '4px',
        }}>{m[1].slice(1, -1)}</Box>
      );
      else if (m[2]) parts.push(<strong key={ki++}>{m[3]}</strong>);
      else if (m[4]) parts.push(<em key={ki++}>{m[5]}</em>);
      last = re.lastIndex;
    }
    if (last < s.length) parts.push(<span key={ki++}>{s.slice(last)}</span>);
    return parts;
  };

  return (
    <Box>
      {text.split('\n').map((line, i) => {
        const isBullet = /^[-*•]\s+/.test(line);
        const isH2 = /^##\s+/.test(line);
        const isH3 = /^###\s+/.test(line);
        const clean = isBullet ? line.replace(/^[-*•]\s+/, '') : isH2 ? line.replace(/^##\s+/, '') : isH3 ? line.replace(/^###\s+/, '') : line;
        if (isH2) return <Typography key={i} variant="subtitle2" fontWeight={700} sx={{ mt: 1.5, mb: 0.5, fontSize: 12.5 }}>{inline(clean, i)}</Typography>;
        if (isH3) return <Typography key={i} variant="body2" fontWeight={700} sx={{ mt: 1, mb: 0.25, fontSize: 12 }}>{inline(clean, i)}</Typography>;
        if (isBullet) return (
          <Box key={i} sx={{ display: 'flex', gap: 0.75, mb: 0.4, alignItems: 'flex-start' }}>
            <Box sx={{ width: 4, height: 4, borderRadius: '50%', flexShrink: 0, mt: '7px', bgcolor: alpha(theme.palette.primary.main, 0.7) }} />
            <Typography variant="body2" sx={{ fontSize: 13, lineHeight: 1.7 }}>{inline(clean, i)}</Typography>
          </Box>
        );
        if (!clean.trim()) return <Box key={i} sx={{ height: 5 }} />;
        return <Typography key={i} variant="body2" sx={{ fontSize: 13, lineHeight: 1.75, mb: 0.2 }}>{inline(clean, i)}</Typography>;
      })}
    </Box>
  );
}

// ── Thinking Steps ────────────────────────────────────────────────────────────
function Thinking({ steps }: { steps: ThinkingStep[] }) {
  const [open, setOpen] = useState(false);
  const theme = useTheme();
  if (!steps.length) return null;
  return (
    <Box sx={{ mb: 1.5 }}>
      <Box
        onClick={() => setOpen(!open)}
        sx={{
          display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'pointer',
          py: 0.35, px: 0.75, borderRadius: 1,
          color: 'text.disabled', fontSize: 11,
          transition: 'all 0.12s',
          '&:hover': { color: 'text.secondary', bgcolor: alpha(theme.palette.primary.main, 0.06) },
        }}
      >
        <Sparkles size={11} />
        <Typography variant="caption" sx={{ fontSize: 11 }}>
          {open ? 'Hide' : 'Show'} {steps.length} thinking steps
        </Typography>
        {open ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
      </Box>
      <Collapse in={open}>
        <Box sx={{
          mt: 0.75, ml: 0.5, pl: 1.5,
          borderLeft: `2px solid ${alpha(theme.palette.primary.main, 0.2)}`,
          display: 'flex', flexDirection: 'column', gap: 0.5,
        }}>
          {steps.map((s, i) => (
            <Box key={i} sx={{ display: 'flex', gap: 0.75 }}>
              <Typography sx={{ fontSize: 11, lineHeight: 1 }}>{s.icon}</Typography>
              <Box>
                <Typography variant="caption" sx={{ fontSize: 10, color: 'primary.main', fontWeight: 600 }}>{s.agent}</Typography>
                <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10, display: 'block', whiteSpace: 'pre-wrap', lineHeight: 1.5 }}>{s.step}</Typography>
              </Box>
            </Box>
          ))}
        </Box>
      </Collapse>
    </Box>
  );
}

// ── SQL Code Block ────────────────────────────────────────────────────────────
function SQLBlock({ sql }: { sql: string }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();

  return (
    <Box sx={{
      my: 1.25, borderRadius: '8px', overflow: 'hidden',
      border: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
    }}>
      <Box sx={{
        px: 1.5, py: 0.6, display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        bgcolor: isDark ? 'rgba(255,255,255,0.04)' : '#F6F8FA',
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
      }}>
        <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 700, color: '#3B82F6', letterSpacing: 0.4 }}>
          SQL
        </Typography>
        <Tooltip title="Copy" arrow>
          <IconButton size="small" onClick={() => { navigator.clipboard.writeText(sql); enqueueSnackbar('Copied', { variant: 'success' }); }} sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'text.secondary' } }}>
            <Copy size={12} />
          </IconButton>
        </Tooltip>
      </Box>
      <Box sx={{ p: 1.5, overflow: 'auto', bgcolor: isDark ? '#0D1117' : '#FAFBFC' }}>
        <Typography component="pre" sx={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11.5, color: isDark ? '#79C0FF' : '#0550AE', lineHeight: 1.65, m: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
          {sql}
        </Typography>
      </Box>
    </Box>
  );
}

// ── Result Preview ────────────────────────────────────────────────────────────
function ResultTable({ results }: { results: ChatMessage['results'] }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  if (!results) return null;
  const { columns, rows, row_count, execution_time_ms } = results;
  const preview = rows.slice(0, 6);

  return (
    <Box sx={{ my: 1.25 }}>
      <Box sx={{ display: 'flex', gap: 0.75, mb: 0.75, alignItems: 'center' }}>
        <Box sx={{ px: 0.75, height: 20, borderRadius: '5px', bgcolor: alpha(theme.palette.primary.main, 0.1), border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`, display: 'flex', alignItems: 'center' }}>
          <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600, color: 'primary.main' }}>{row_count} rows</Typography>
        </Box>
        {execution_time_ms !== undefined && (
          <Box sx={{ px: 0.75, height: 20, borderRadius: '5px', bgcolor: alpha('#22C55E', 0.08), border: `1px solid ${alpha('#22C55E', 0.2)}`, display: 'flex', alignItems: 'center' }}>
            <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600, color: '#22C55E' }}>{execution_time_ms.toFixed(1)}ms</Typography>
          </Box>
        )}
      </Box>
      <Box sx={{ overflow: 'auto', borderRadius: '8px', border: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}` }}>
        <Box component="table" sx={{ width: '100%', borderCollapse: 'collapse', fontFamily: "'JetBrains Mono', monospace", fontSize: 11.5 }}>
          <Box component="thead">
            <Box component="tr">
              {columns.map((c) => (
                <Box key={c} component="th" sx={{ px: 1.5, py: 0.65, textAlign: 'left', whiteSpace: 'nowrap', fontWeight: 600, fontSize: 10.5, color: 'text.secondary', bgcolor: isDark ? 'rgba(255,255,255,0.03)' : '#F6F8FA', borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.07)'}` }}>
                  {c}
                </Box>
              ))}
            </Box>
          </Box>
          <Box component="tbody">
            {preview.map((row, i) => (
              <Box key={i} component="tr" sx={{ '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.02)' } }}>
                {row.map((cell, j) => (
                  <Box key={j} component="td" sx={{ px: 1.5, py: 0.55, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', borderBottom: i < preview.length - 1 ? `1px solid ${isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)'}` : 'none', color: cell === null ? 'text.disabled' : 'text.primary', fontStyle: cell === null ? 'italic' : 'normal' }}>
                    {cell === null ? 'null' : String(cell)}
                  </Box>
                ))}
              </Box>
            ))}
          </Box>
        </Box>
      </Box>
      {rows.length > 6 && (
        <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10.5, mt: 0.5, display: 'block' }}>
          Showing {preview.length} of {row_count} rows
        </Typography>
      )}
    </Box>
  );
}

// ── Typing Animation ──────────────────────────────────────────────────────────
function TypingDots() {
  const theme = useTheme();
  return (
    <Box sx={{ display: 'flex', gap: 0.4, alignItems: 'center', py: 0.5 }}>
      {[0, 1, 2].map((i) => (
        <Box key={i} sx={{
          width: 5, height: 5, borderRadius: '50%',
          bgcolor: alpha(theme.palette.primary.main, 0.5),
          animation: 'typeDot 1.3s ease-in-out infinite',
          animationDelay: `${i * 0.18}s`,
          '@keyframes typeDot': {
            '0%, 60%, 100%': { transform: 'translateY(0)', opacity: 0.4 },
            '30%': { transform: 'translateY(-4px)', opacity: 1 },
          },
        }} />
      ))}
    </Box>
  );
}

// ── Message Bubble ────────────────────────────────────────────────────────────
function Bubble({ msg }: { msg: ChatMessage }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isUser = msg.role === 'user';

  if (isUser) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', px: 2, mb: 2 }}>
        <Box sx={{
          maxWidth: '82%', px: 1.75, py: 1.1,
          borderRadius: '16px 16px 4px 16px',
          bgcolor: theme.palette.primary.main,
          color: '#fff',
          boxShadow: `0 2px 12px ${alpha(theme.palette.primary.main, 0.25)}`,
        }}>
          <Typography variant="body2" sx={{ fontSize: 13, lineHeight: 1.65, color: 'inherit', whiteSpace: 'pre-wrap' }}>
            {msg.content}
          </Typography>
        </Box>
      </Box>
    );
  }

  return (
    <Box sx={{ px: 2, mb: 2 }}>
      {/* Bot avatar row */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Box sx={{
          width: 24, height: 24, borderRadius: '7px',
          background: 'linear-gradient(135deg, #10B981, #059669)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          boxShadow: '0 2px 6px rgba(16,185,129,0.25)', flexShrink: 0,
        }}>
          <Bot size={13} style={{ color: '#fff' }} />
        </Box>
        <Typography variant="caption" sx={{ fontSize: 11, fontWeight: 600, color: '#10B981' }}>AI Assistant</Typography>
      </Box>

      {/* Content */}
      <Box sx={{ ml: 4 }}>
        {msg.thinking && msg.thinking.length > 0 && <Thinking steps={msg.thinking} />}
        {msg.sql && <SQLBlock sql={msg.sql} />}
        {msg.results && <ResultTable results={msg.results} />}
        {msg.content && <MD text={msg.content} />}
        {msg.loading && <TypingDots />}
        {msg.error && (
          <Box sx={{
            mt: 0.75, px: 1.25, py: 0.9, borderRadius: '8px',
            bgcolor: alpha(theme.palette.error.main, 0.06),
            border: `1px solid ${alpha(theme.palette.error.main, 0.2)}`,
          }}>
            <Typography variant="caption" color="error.main" sx={{ fontSize: 12 }}>
              {msg.error}
            </Typography>
          </Box>
        )}
      </Box>
    </Box>
  );
}

// ── Suggestion chips ──────────────────────────────────────────────────────────
const SUGGESTIONS = [
  { q: 'Show all tables and row counts', icon: '📋' },
  { q: 'What are the top 10 records?', icon: '🔝' },
  { q: 'Find NULL values in key columns', icon: '🔍' },
  { q: 'Show me the table structure', icon: '🏗️' },
];

// ── Main Panel ────────────────────────────────────────────────────────────────
export default function DatabaseChat() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const scrollRef = useRef<HTMLDivElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const [input, setInput] = useState('');

  const {
    selectedConnectionIds, chatMessages, addChatMessage,
    updateLastMessage, chatLoading, setChatLoading, clearChat,
  } = useDatabaseStore();

  // Auto-scroll
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [chatMessages]);

  // Auto-resize textarea
  useEffect(() => {
    const el = textRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 150) + 'px';
  }, [input]);

  const send = useCallback(async () => {
    const q = input.trim();
    if (!q || chatLoading) return;
    if (selectedConnectionIds.length === 0) {
      enqueueSnackbar('Select at least one database connection first', { variant: 'warning' });
      return;
    }
    setInput('');
    if (textRef.current) textRef.current.style.height = 'auto';

    addChatMessage({ id: `u-${Date.now()}`, role: 'user', content: q, timestamp: Date.now() });
    addChatMessage({ id: `a-${Date.now()}`, role: 'assistant', content: '', thinking: [], loading: true, timestamp: Date.now() });
    setChatLoading(true);

    try {
      await databaseApi.nlQueryStream(q, selectedConnectionIds, (event) => {
        const last = useDatabaseStore.getState().chatMessages.at(-1);
        switch (event.type) {
          case 'thinking':
            updateLastMessage({ thinking: [...(last?.thinking ?? []), event.data as ThinkingStep] });
            break;
          case 'sql': updateLastMessage({ sql: event.data as string }); break;
          case 'results': updateLastMessage({ results: event.data as ChatMessage['results'] }); break;
          case 'text': updateLastMessage({ content: event.data as string, loading: false }); break;
          case 'error': updateLastMessage({ error: event.data as string, loading: false }); break;
          case 'done': updateLastMessage({ loading: false }); break;
        }
      });
    } catch (e) {
      updateLastMessage({ error: (e as Error).message, loading: false });
    } finally {
      setChatLoading(false);
    }
  }, [input, chatLoading, selectedConnectionIds, addChatMessage, updateLastMessage, setChatLoading, enqueueSnackbar]);

  const onKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  const canSend = !!input.trim() && !chatLoading && selectedConnectionIds.length > 0;
  const noConn = selectedConnectionIds.length === 0;

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      {/* ── Header ── */}
      <Box sx={{
        px: 1.75, height: 40, display: 'flex', alignItems: 'center', gap: 0.75, flexShrink: 0,
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'}`,
      }}>
        <Bot size={14} style={{ color: '#10B981', flexShrink: 0 }} />
        <Typography variant="caption" fontWeight={600} sx={{ flex: 1, fontSize: 11.5, color: 'text.primary' }}>
          AI Assistant
        </Typography>

        {selectedConnectionIds.length > 0 && (
          <Box sx={{ px: 0.75, height: 20, borderRadius: '5px', bgcolor: alpha('#22C55E', 0.1), border: `1px solid ${alpha('#22C55E', 0.2)}`, display: 'flex', alignItems: 'center' }}>
            <Typography variant="caption" sx={{ fontSize: 10, fontWeight: 600, color: '#22C55E' }}>
              {selectedConnectionIds.length} connected
            </Typography>
          </Box>
        )}

        {chatMessages.length > 0 && (
          <Tooltip title="Clear conversation" arrow>
            <IconButton size="small" onClick={clearChat} aria-label="Clear chat" sx={{ p: 0.4, color: 'text.disabled', '&:hover': { color: 'text.secondary' } }}>
              <Trash2 size={13} />
            </IconButton>
          </Tooltip>
        )}
      </Box>

      {/* ── Messages ── */}
      <Box
        ref={scrollRef}
        role="log"
        aria-live="polite"
        aria-label="Chat messages"
        sx={{ flex: 1, overflowY: 'auto', minHeight: 0, pt: 1.5,
          // Premium scrollbar
          '&::-webkit-scrollbar': { width: 4 },
          '&::-webkit-scrollbar-track': { background: 'transparent' },
          '&::-webkit-scrollbar-thumb': { background: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)', borderRadius: 2 },
          '&::-webkit-scrollbar-thumb:hover': { background: isDark ? 'rgba(255,255,255,0.18)' : 'rgba(0,0,0,0.18)' },
        }}
      >
        {chatMessages.length === 0 ? (
          /* ── Empty State ── */
          <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', px: 2, gap: 2 }}>
            <Box sx={{
              width: 48, height: 48, borderRadius: '14px',
              background: 'linear-gradient(135deg, rgba(16,185,129,0.12), rgba(59,130,246,0.12))',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              border: `1px solid ${alpha('#10B981', 0.2)}`,
            }}>
              <Bot size={22} style={{ color: alpha('#10B981', 0.7) }} />
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography variant="body2" fontWeight={600} sx={{ fontSize: 13.5, mb: 0.5 }}>
                Ask about your data
              </Typography>
              <Typography variant="caption" color="text.disabled" sx={{ fontSize: 11.5 }}>
                {noConn ? '⚠️ Select a connection using the checkboxes' : 'Questions in plain English, answers in structured data'}
              </Typography>
            </Box>

            {/* Suggestions */}
            {!noConn && (
              <Box sx={{ width: '100%', display: 'flex', flexDirection: 'column', gap: 0.75 }}>
                {SUGGESTIONS.map(({ q, icon }) => (
                  <Box
                    key={q}
                    role="button"
                    tabIndex={0}
                    onClick={() => setInput(q)}
                    onKeyDown={(e) => { if (e.key === 'Enter') setInput(q); }}
                    sx={{
                      display: 'flex', alignItems: 'center', gap: 1,
                      px: 1.25, py: 0.9, borderRadius: '10px', cursor: 'pointer',
                      border: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'}`,
                      transition: 'all 0.15s',
                      outline: 'none',
                      '&:hover': {
                        borderColor: alpha(theme.palette.primary.main, 0.3),
                        bgcolor: alpha(theme.palette.primary.main, 0.04),
                      },
                      '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
                    }}
                  >
                    <Typography sx={{ fontSize: 14 }}>{icon}</Typography>
                    <Typography variant="caption" sx={{ fontSize: 12, color: 'text.secondary' }}>{q}</Typography>
                  </Box>
                ))}
              </Box>
            )}
          </Box>
        ) : (
          chatMessages.map((msg) => <Bubble key={msg.id} msg={msg} />)
        )}
      </Box>

      {/* ── Input bar ── */}
      <Box sx={{
        px: 1.5, pt: 1, pb: 1.25, flexShrink: 0,
        borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
      }}>
        <Box sx={{
          display: 'flex', alignItems: 'flex-end', gap: 0.75,
          px: 1.25, py: 0.85, borderRadius: '12px',
          bgcolor: isDark ? 'rgba(255,255,255,0.05)' : '#F3F4F6',
          border: `1.5px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.09)'}`,
          transition: 'border-color 0.15s, box-shadow 0.15s',
          '&:focus-within': {
            borderColor: alpha(theme.palette.primary.main, 0.5),
            boxShadow: `0 0 0 3px ${alpha(theme.palette.primary.main, 0.07)}`,
          },
        }}>
          <Box
            component="textarea"
            ref={textRef}
            value={input}
            onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setInput(e.target.value)}
            onKeyDown={onKey}
            placeholder={noConn ? 'Select a connection first…' : 'Ask about your data…'}
            disabled={chatLoading}
            rows={1}
            aria-label="Chat input"
            aria-multiline={true}
            sx={{
              flex: 1, border: 'none', outline: 'none', resize: 'none',
              background: 'transparent', fontFamily: 'inherit',
              fontSize: 13, lineHeight: 1.55, color: 'text.primary',
              minHeight: 22, maxHeight: 150, overflowY: 'auto',
              '&::placeholder': { color: isDark ? 'rgba(255,255,255,0.28)' : 'rgba(0,0,0,0.32)' },
              '&:disabled': { opacity: 0.45, cursor: 'not-allowed' },
            }}
          />

          <IconButton
            onClick={send}
            disabled={!canSend}
            size="small"
            aria-label="Send message"
            sx={{
              width: 30, height: 30, borderRadius: '50%', flexShrink: 0,
              bgcolor: canSend ? theme.palette.primary.main : isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)',
              color: canSend ? '#fff' : 'text.disabled',
              transition: 'all 0.18s',
              '&:hover': { bgcolor: canSend ? theme.palette.primary.dark : undefined, transform: canSend ? 'scale(1.06)' : undefined },
              '&.Mui-disabled': { bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.06)', color: 'text.disabled' },
            }}
          >
            {chatLoading
              ? <CircularProgress size={13} sx={{ color: 'inherit' }} />
              : <ArrowUp size={15} />
            }
          </IconButton>
        </Box>
        <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10, mt: 0.5, display: 'block', textAlign: 'center' }}>
          Enter to send · Shift+Enter for new line
        </Typography>
      </Box>
    </Box>
  );
}
