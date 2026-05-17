/**
 * WorkspaceChat — right-panel AI chat with context-awareness and inline citations.
 *
 * Features:
 *  - Context header (active document + selected docs + selected text)
 *  - Quick actions (Summarize, Extract, Q&A)
 *  - Inline citations: [1], [2] in AI responses become clickable chips
 *  - Message thread with timing badges
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import {
  Box, Typography, Button, Chip, IconButton, Tooltip,
  alpha, CircularProgress, Popover,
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
} from '@mui/icons-material';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';

import { useWorkspaceStore } from '@/stores/useWorkspaceStore';
import { useUIStore } from '@/stores/useUIStore';
import { useChatHistory, historyKey } from '@/hooks/useChatHistory';
import { useCreateSession, SESSIONS_KEY } from '@/hooks/useChatSessions';
import { chatApi } from '@/api/chat';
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

  // Auto-scroll
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length]);

  // ── Build the effective doc IDs for queries ───────────────────────────
  const getEffectiveDocIds = useCallback((): string[] | undefined => {
    // Priority: explicit multi-select > active document > all
    if (selectedDocIds.length > 0) return selectedDocIds;
    if (activeDocument) return [activeDocument.id];
    return undefined;
  }, [selectedDocIds, activeDocument]);

  // ── Send Message ──────────────────────────────────────────────────────
  const sendMessage = useMutation({
    mutationFn: async ({ sessionId, query }: { sessionId: string; query: string }) => {
      return chatApi.sendMessage(sessionId, {
        query,
        document_ids: getEffectiveDocIds(),
        top_k: 10,
        use_cache: true,
      });
    },
    onSuccess: (response, { sessionId }) => {
      // Store citations from this response
      if (response.citations?.length) {
        setLatestCitations(response.citations);
      }
      // Store response metadata for debug panel
      setLastResponse({
        retrievalTimeMs: response.retrieval_time_ms,
        generationTimeMs: response.generation_time_ms,
        totalTimeMs: response.total_time_ms,
        confidenceScore: response.confidence_score,
        confidenceLevel: response.confidence_level,
        hallucinationRisk: response.hallucination_risk,
      });
      queryClient.invalidateQueries({ queryKey: historyKey(sessionId) });
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Error: ${err.message}`, { variant: 'error' });
    },
  });

  const handleSend = useCallback(async (overrideQuery?: string) => {
    const query = overrideQuery ?? input.trim();
    if (!query) return;

    let fullQuery = query;
    if (selectedText && !overrideQuery) {
      fullQuery = `Regarding this text: "${selectedText}"\n\n${query}`;
      setSelectedText(null);
    }

    if (!overrideQuery) setInput('');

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
        return;
      }
    }

    sendMessage.mutate({ sessionId, query: fullQuery });
  }, [input, activeChatId, activeDocument, selectedText, selectedDocIds, createSession, sendMessage, setActiveChatId, setSelectedText, getEffectiveDocIds]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isSending = sendMessage.isPending || createSession.isPending;
  const effectiveDocIds = getEffectiveDocIds();
  const contextLabel = selectedDocIds.length > 0
    ? `${selectedDocIds.length} doc${selectedDocIds.length !== 1 ? 's' : ''} selected`
    : activeDocument
      ? activeDocument.name
      : 'All documents';

  const bg = isDark ? '#0D1117' : '#FAFBFC';
  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  return (
    <Box
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        bgcolor: isDark ? alpha('#0D1117', 0.92) : alpha('#FAFBFC', 0.95),
        backdropFilter: 'blur(16px)',
        borderLeft: `1px solid ${border}`,
        overflow: 'hidden',
      }}
    >
      {/* ── Header ──────────────────────────────────────────────────────── */}
      <Box
        sx={{
          px: 1.5, py: 0.75,
          borderBottom: `1px solid ${border}`,
          display: 'flex', alignItems: 'center', gap: 1,
        }}
      >
        <SmartToyRounded sx={{ fontSize: 16, color: theme.palette.primary.main }} />
        <Typography sx={{ fontSize: '0.75rem', fontWeight: 700, flex: 1 }}>
          AI Assistant
        </Typography>
        <Tooltip title={debugOpen ? 'Hide debug info' : 'Show retrieval debug'}>
          <IconButton
            size="small"
            onClick={() => setDebugOpen(!debugOpen)}
            sx={{
              p: 0.3,
              color: debugOpen ? theme.palette.warning.main : 'text.disabled',
              bgcolor: debugOpen ? alpha(theme.palette.warning.main, 0.1) : 'transparent',
              '&:hover': { color: theme.palette.warning.main },
            }}
          >
            <Box
              component="span"
              sx={{ fontSize: 10, fontWeight: 800, fontFamily: 'monospace' }}
            >
              DBG
            </Box>
          </IconButton>
        </Tooltip>
      </Box>

      {/* ── Context Header ──────────────────────────────────────────────── */}
      <Box sx={{ px: 1.5, py: 0.5, borderBottom: `1px solid ${border}`, bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.01)' }}>
        {/* Document context */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: selectedText ? 0.4 : 0 }}>
          <DescriptionOutlined sx={{ fontSize: 12, color: theme.palette.primary.main }} />
          <Typography sx={{ fontSize: '0.62rem', fontWeight: 600, color: theme.palette.primary.main, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {contextLabel}
          </Typography>
        </Box>

        {/* Selected text */}
        {selectedText && (
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5 }}>
            <PushPin sx={{ fontSize: 10, color: theme.palette.warning.main, mt: 0.2 }} />
            <Typography sx={{ fontSize: '0.58rem', color: 'text.secondary', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              "{selectedText.slice(0, 80)}{selectedText.length > 80 ? '…' : ''}"
            </Typography>
            <IconButton size="small" onClick={() => setSelectedText(null)} sx={{ p: 0, color: 'text.disabled' }}>
              <Close sx={{ fontSize: 10 }} />
            </IconButton>
          </Box>
        )}
      </Box>

      {/* ── Quick Actions ───────────────────────────────────────────────── */}
      {(activeDocument || selectedDocIds.length > 0) && messages.length === 0 && (
        <Box sx={{ px: 1.5, py: 0.75, display: 'flex', gap: 0.4, flexWrap: 'wrap', borderBottom: `1px solid ${border}` }}>
          {QUICK_ACTIONS.map((action) => (
            <Chip
              key={action.label}
              icon={<action.icon sx={{ fontSize: '12px !important' }} />}
              label={action.label}
              size="small"
              onClick={() => handleSend(action.prompt)}
              sx={{
                height: 22, fontSize: '0.62rem', fontWeight: 600,
                bgcolor: alpha(theme.palette.primary.main, isDark ? 0.08 : 0.06),
                color: theme.palette.primary.main,
                border: `1px solid ${alpha(theme.palette.primary.main, 0.15)}`,
                cursor: 'pointer',
                '&:hover': { bgcolor: alpha(theme.palette.primary.main, isDark ? 0.14 : 0.10) },
                '& .MuiChip-icon': { color: theme.palette.primary.main },
              }}
            />
          ))}
        </Box>
      )}

      {/* ── Messages ────────────────────────────────────────────────────── */}
      <Box
        sx={{
          flex: 1, overflowY: 'auto', px: 1.5, py: 1,
          display: 'flex', flexDirection: 'column', gap: 1.5,
          '&::-webkit-scrollbar': { width: 4 },
          '&::-webkit-scrollbar-thumb': { bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.12)', borderRadius: 2 },
        }}
      >
        {messages.length === 0 && !isSending ? (
          <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', gap: 1.5, opacity: 0.6 }}>
            <AutoAwesomeRounded sx={{ fontSize: 32, color: theme.palette.primary.main }} />
            <Typography sx={{ fontSize: '0.8rem', fontWeight: 600, textAlign: 'center' }}>
              {activeDocument || selectedDocIds.length > 0
                ? `Ask about your documents`
                : 'Select a document to start'}
            </Typography>
            <Typography sx={{ fontSize: '0.68rem', color: 'text.disabled', textAlign: 'center' }}>
              {activeDocument || selectedDocIds.length > 0
                ? 'Use quick actions or type a question'
                : 'Open a document from the sidebar'}
            </Typography>
          </Box>
        ) : (
          messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} citations={latestCitations} onFollowUp={(text) => { setInput(text); }} />
          ))
        )}

        {isSending && (
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, py: 0.5 }}>
            <Box
              sx={{
                width: 24, height: 24, borderRadius: '50%', flexShrink: 0,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                bgcolor: alpha(theme.palette.primary.main, 0.12),
              }}
            >
              <SmartToyRounded sx={{ fontSize: 13, color: theme.palette.primary.main }} />
            </Box>
            <Box
              sx={{
                px: 1.25, py: 0.75,
                borderRadius: '10px 10px 10px 2px',
                bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
                display: 'flex', alignItems: 'center', gap: 0.5,
              }}
            >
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
          </Box>
        )}

        <div ref={messagesEndRef} />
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
      <Box
        sx={{
          px: 1.5, py: 0.75,
          borderTop: `1px solid ${border}`,
          bgcolor: isDark ? 'rgba(0,0,0,0.2)' : 'rgba(0,0,0,0.02)',
        }}
      >
        <Box
          sx={{
            display: 'flex', alignItems: 'flex-end', gap: 0.75,
            p: 0.75,
            borderRadius: '8px',
            border: `1px solid ${border}`,
            bgcolor: isDark ? 'rgba(255,255,255,0.04)' : '#fff',
            '&:focus-within': {
              borderColor: alpha(theme.palette.primary.main, 0.5),
              boxShadow: `0 0 0 2px ${alpha(theme.palette.primary.main, 0.1)}`,
            },
            transition: 'all 0.15s',
          }}
        >
          <Box
            component="textarea"
            data-workspace-chat-input
            value={input}
            onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={activeDocument ? `Ask about ${activeDocument.name}…` : 'Ask your documents…'}
            rows={1}
            sx={{
              flex: 1, border: 'none', outline: 'none', resize: 'none',
              bgcolor: 'transparent', color: 'text.primary',
              fontFamily: 'inherit', fontSize: '0.78rem', lineHeight: 1.5,
              '&::placeholder': { color: 'text.disabled' },
              maxHeight: 100, overflowY: 'auto',
            }}
          />
          <IconButton
            size="small"
            onClick={() => handleSend()}
            disabled={!input.trim() || isSending}
            sx={{
              bgcolor: theme.palette.primary.main,
              color: '#fff',
              width: 28, height: 28,
              '&:hover': { bgcolor: theme.palette.primary.dark },
              '&.Mui-disabled': { bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)', color: 'text.disabled' },
            }}
          >
            <Send sx={{ fontSize: 14 }} />
          </IconButton>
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

/* ── Inline Citation Rendering ────────────────────────────────────────────── */
function CitationContent({ content, citations }: { content: string; citations: Citation[] }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const parts = parseContentWithCitations(content);

  return (
    <Typography
      component="div"
      sx={{
        fontSize: '0.76rem', lineHeight: 1.7,
        color: theme.palette.text.primary,
        whiteSpace: 'pre-wrap', wordBreak: 'break-word',
      }}
    >
      {parts.map((part, i) => {
        if (part.type === 'text') {
          return <span key={i}>{part.text}</span>;
        }
        // Citation chip
        const citation = citations[part.index - 1]; // 1-indexed
        return (
          <CitationChip key={i} index={part.index} citation={citation} />
        );
      })}
    </Typography>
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
