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

import { memo, lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import {
  Box, Paper, Typography, TextField, IconButton, Chip, CircularProgress, Collapse,
  Tooltip, Divider, Dialog, DialogTitle, DialogContent,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';
import {
  SendRounded, StopRounded, BoltRounded, AutoAwesomeRounded,
  ExpandMoreRounded, ExpandLessRounded, CheckCircleRounded, ErrorRounded,
  RadioButtonUncheckedRounded, BuildRounded, HistoryRounded, AddRounded,
  DeleteOutlineRounded, ChatBubbleOutlineRounded, AutoGraphRounded, CloseRounded,
  ImageRounded, TableViewRounded, ScheduleRounded, PublicRounded, StorageRounded,
  TravelExploreRounded,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';

import { downloadCsv, downloadChartPng, safeFileName } from '@/utils/exportData';
import MarkdownRenderer from '@/components/common/MarkdownRenderer';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import ChartView from '@/components/database/ChartView';
import DatabasePanel from '@/components/agent/DatabasePanel';
// Heavy (echarts + echarts-gl) — only loaded when the user opens the Chart Studio.
const ChartStudio = lazy(() => import('@/components/database/ChartStudio'));
import type { ChartSpec } from '@/stores/useDatabaseStore';
import { getConnectionStatus } from '@/api/integrations';
import {
  runAgentStream, resumeAgentStream,
  type AgentStreamEvent, type ThinkingEvent, type ActionEvent,
  type DbStepEvent, type DbSubstepEvent, type DbVerificationEvent,
  type ConfirmationRequiredEvent, type SearchPayload,
} from '@/api/agent';
import {
  useAgentStore, type AgentMessage, type TimelineItem,
  type DbTimelineItem, type DbResultPreview,
} from '@/stores/useAgentStore';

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

// ── DB-query timeline upserts (nested sub-steps fold onto a parent db item) ────

function applyDbStep(timeline: TimelineItem[], data: DbStepEvent): TimelineItem[] {
  const idx = timeline.findIndex((t) => t.kind === 'db' && t.id === data.id);
  if (idx >= 0) {
    const copy = [...timeline];
    const prev = copy[idx] as DbTimelineItem;
    copy[idx] = { ...prev, status: data.status, question: data.question ?? prev.question };
    return copy;
  }
  return [...timeline, { kind: 'db', id: data.id, question: data.question, status: data.status }];
}

function patchDb(timeline: TimelineItem[], parent: string, patch: Partial<DbTimelineItem>): TimelineItem[] {
  const idx = timeline.findIndex((t) => t.kind === 'db' && t.id === parent);
  if (idx < 0) return timeline;
  const copy = [...timeline];
  copy[idx] = { ...(copy[idx] as DbTimelineItem), ...patch };
  return copy;
}

function applyDbSubstep(timeline: TimelineItem[], data: DbSubstepEvent): TimelineItem[] {
  const ev = data.event || { type: '', data: null };
  if (ev.type === 'sql' && typeof ev.data === 'string') return patchDb(timeline, data.parent, { sql: ev.data });
  if (ev.type === 'results' && ev.data && typeof ev.data === 'object')
    return patchDb(timeline, data.parent, { results: ev.data as DbResultPreview });
  if (ev.type === 'chart' && ev.data && typeof ev.data === 'object')
    return patchDb(timeline, data.parent, { chart: ev.data as ChartSpec });
  return timeline;
}

function applyDbVerification(timeline: TimelineItem[], data: DbVerificationEvent): TimelineItem[] {
  return patchDb(timeline, data.parent, {
    verification: { verdict: data.verdict, label: data.label, checks: data.checks },
  });
}

/** Build the confirmation-modal body from a confirmation_required event. */
function buildConfirmMessage(req: ConfirmationRequiredEvent): string {
  if (req.kind === 'db') {
    const parts: string[] = [];
    if (req.operation) parts.push(`Operation: ${req.operation}`);
    if (req.risk_level) parts.push(`Risk: ${req.risk_level}`);
    if (req.sql) parts.push(`\n${req.sql}`);
    return parts.join('\n') || req.summary;
  }
  const params = req.params
    ? Object.entries(req.params)
        .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
        .join('\n')
    : '';
  return `${req.summary}${params ? `\n\n${params}` : ''}`;
}

function fmtCell(v: unknown): string {
  if (v == null) return '—';
  const s = String(v);
  return s.length > 40 ? `${s.slice(0, 40)}…` : s;
}

function DbMiniTable({ results }: { results: DbResultPreview }) {
  const theme = useTheme();
  const cols = (results.columns ?? []) as unknown[];
  const rows = (results.rows ?? []) as unknown[][];
  const rowCount = results.row_count ?? rows.length;
  if (!cols.length && !rows.length) return null;
  const showCols = cols.slice(0, 6);
  const showRows = rows.slice(0, 5);
  const cell = { px: 1, py: 0.5, whiteSpace: 'nowrap' as const, fontSize: 11.5 };
  return (
    <Box sx={{ mt: 0.75 }}>
      <Box sx={{ overflowX: 'auto', border: `1px solid ${theme.palette.divider}`, borderRadius: 1 }}>
        <Box component="table" sx={{ borderCollapse: 'collapse', width: '100%' }}>
          <Box component="thead">
            <Box component="tr">
              {showCols.map((c, i) => (
                <Box key={i} component="th" sx={{ ...cell, textAlign: 'left', fontWeight: 600, borderBottom: `1px solid ${theme.palette.divider}` }}>
                  {String(c)}
                </Box>
              ))}
            </Box>
          </Box>
          <Box component="tbody">
            {showRows.map((r, ri) => (
              <Box key={ri} component="tr">
                {showCols.map((_, ci) => (
                  <Box key={ci} component="td" sx={{ ...cell, maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis', borderBottom: `1px solid ${alpha(theme.palette.divider, 0.5)}` }}>
                    {fmtCell((r as unknown[])[ci])}
                  </Box>
                ))}
              </Box>
            ))}
          </Box>
        </Box>
      </Box>
      <Typography variant="caption" color="text.disabled" sx={{ mt: 0.25, display: 'block' }}>
        {rowCount} row{rowCount === 1 ? '' : 's'}
        {rows.length > showRows.length ? ` · showing ${showRows.length}` : ''}
        {cols.length > showCols.length ? ` · ${cols.length} cols` : ''}
      </Typography>
    </Box>
  );
}

// One DB-query block in the timeline: question + ✓/⚠️ verdict + SQL + a Table/Chart
// toggle (chart shown only when the agent returned a chart spec for this result).
// Lean reasoning step: question + verified badge + SQL + any warnings. The DATA
// (chart / table) is surfaced in the answer via <DbResultCard>, not here — so the
// Reasoning panel stays compact and the result shows in the actual answer.
function DbTimelineBlock({ item }: { item: DbTimelineItem }) {
  const theme = useTheme();
  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
        <Typography variant="body2" sx={{ fontWeight: 500, color: 'text.primary' }}>
          {item.question || 'Database query'}
        </Typography>
        <StatusMarker status={item.status === 'awaiting_confirmation' ? 'running' : item.status} />
        {item.verification && (
          <Chip
            size="small"
            label={item.verification.label}
            sx={{
              height: 18, fontSize: 10.5, fontWeight: 600,
              bgcolor: alpha(item.verification.verdict === 'warn' ? theme.palette.warning.main : theme.palette.success.main, 0.15),
              color: item.verification.verdict === 'warn' ? theme.palette.warning.main : theme.palette.success.main,
            }}
          />
        )}
      </Box>
      {item.sql && (
        <Box
          component="pre"
          sx={{
            mt: 0.5, p: 0.85, m: 0, borderRadius: 1, overflowX: 'auto',
            bgcolor: alpha(theme.palette.text.primary, 0.05),
            fontFamily: 'monospace', fontSize: 10.5, whiteSpace: 'pre-wrap', wordBreak: 'break-word',
          }}
        >
          {item.sql}
        </Box>
      )}
      {item.verification && item.verification.checks.length > 0 && (
        <Typography variant="caption" sx={{ display: 'block', color: 'warning.main', mt: 0.5, fontSize: 10.5 }}>
          {item.verification.checks.join(' · ')}
        </Typography>
      )}
    </Box>
  );
}

// The DATA CARD shown in the ANSWER (not the reasoning box): a verified result with
// a Chart/Table toggle + a "Customize / 3D" studio. Defaults to the chart.
function DbResultCard({ item }: { item: DbTimelineItem }) {
  const theme = useTheme();
  const rowsN = item.results?.rows?.length ?? 0;
  const chartType = item.chart?.type;
  const hasChart = !!(item.chart && rowsN > 0 && chartType && chartType !== 'table' && chartType !== 'none');
  const [userView, setUserView] = useState<'table' | 'chart' | null>(null);
  const [studioOpen, setStudioOpen] = useState(false);
  const chartBoxRef = useRef<HTMLDivElement>(null);
  const effectiveView: 'table' | 'chart' = userView ?? (hasChart && rowsN > 1 ? 'chart' : 'table');
  if (!item.results || rowsN === 0) return null;

  const cols = (item.results.columns ?? []).map(String);
  const rows = (item.results.rows ?? []) as unknown[][];
  const fileBase = safeFileName(item.question || 'agent-result');
  const savePng = () =>
    downloadChartPng(chartBoxRef.current, `${fileBase}.png`, theme.palette.background.paper);
  return (
    <Paper variant="outlined" sx={{ mt: 1.25, p: 1.25, borderRadius: 2 }}>
      <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center', flexWrap: 'wrap', mb: 0.75 }}>
        {item.verification && (
          <Chip
            size="small"
            label={item.verification.label}
            sx={{
              height: 20, fontSize: 11, fontWeight: 600,
              bgcolor: alpha(item.verification.verdict === 'warn' ? theme.palette.warning.main : theme.palette.success.main, 0.15),
              color: item.verification.verdict === 'warn' ? theme.palette.warning.main : theme.palette.success.main,
            }}
          />
        )}
        <Box sx={{ flex: 1 }} />
        {hasChart && (['chart', 'table'] as const).map((v) => (
          <Chip
            key={v}
            size="small"
            label={v === 'table' ? 'Table' : 'Chart'}
            onClick={() => setUserView(v)}
            color={effectiveView === v ? 'primary' : 'default'}
            variant={effectiveView === v ? 'filled' : 'outlined'}
            sx={{ height: 22, fontSize: 11, textTransform: 'capitalize' }}
          />
        ))}
        <Chip
          size="small"
          icon={<AutoGraphRounded sx={{ fontSize: 15 }} />}
          label="Customize / 3D"
          onClick={() => setStudioOpen(true)}
          variant="outlined"
          sx={{ height: 22, fontSize: 11 }}
        />
        {/* Export: PNG of the chart (when a chart is showing) + CSV of the data. */}
        {effectiveView === 'chart' && hasChart && (
          <Chip
            size="small"
            icon={<ImageRounded sx={{ fontSize: 15 }} />}
            label="PNG"
            onClick={savePng}
            variant="outlined"
            sx={{ height: 22, fontSize: 11 }}
          />
        )}
        <Chip
          size="small"
          icon={<TableViewRounded sx={{ fontSize: 15 }} />}
          label="CSV"
          onClick={() => downloadCsv(cols, rows, `${fileBase}.csv`)}
          variant="outlined"
          sx={{ height: 22, fontSize: 11 }}
        />
      </Box>
      {effectiveView === 'chart' && hasChart ? (
        <Box ref={chartBoxRef} sx={{ height: 320, position: 'relative' }}>
          <ChartView spec={item.chart!} columns={cols} rows={rows} />
        </Box>
      ) : (
        <DbMiniTable results={item.results} />
      )}

      <Dialog open={studioOpen} onClose={() => setStudioOpen(false)} maxWidth="lg" fullWidth>
        <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1.25 }}>
          <AutoGraphRounded fontSize="small" color="primary" />
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>Chart Studio</Typography>
          <IconButton size="small" onClick={() => setStudioOpen(false)} sx={{ ml: 'auto' }}>
            <CloseRounded fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers>
          <Suspense fallback={<Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box>}>
            <ChartStudio
              columns={(item.results.columns ?? []).map(String)}
              rows={(item.results.rows ?? []) as unknown[][]}
              height={460}
            />
          </Suspense>
        </DialogContent>
      </Dialog>
    </Paper>
  );
}

// Pull the most recent DB result out of a message's timeline, to show in the answer.
function lastDbResult(timeline?: TimelineItem[]): DbTimelineItem | undefined {
  if (!timeline) return undefined;
  for (let i = timeline.length - 1; i >= 0; i--) {
    const it = timeline[i];
    if (it.kind === 'db' && it.results && (it.results.rows?.length ?? 0) > 0) return it;
  }
  return undefined;
}

// Compress an assistant answer into a short summary for conversation memory.
// A full answer can be huge (paragraphs + CSV/SQL/table dumps); sending it verbatim
// on every follow-up burns tokens and blows the context window. We strip fenced
// blocks (code/CSV/SQL/JSON) and table rows, collapse whitespace, and cap the length —
// enough for the agent to recall what was asked/answered (e.g. after a Choice Chip)
// without re-sending the entire response.
function summarizeAnswer(text: string): string {
  let t = text
    .replace(/```[\s\S]*?```/g, ' ')       // fenced code / CSV / SQL / JSON blocks
    .replace(/^\s*\|.*\|\s*$/gm, '')        // markdown table rows
    .replace(/^\s*[-=]{3,}\s*$/gm, '')      // rules / separators
    .replace(/\s+/g, ' ')
    .trim();
  if (t.length > 240) t = `${t.slice(0, 240).replace(/\s+\S*$/, '')}…`;
  return t;
}

function oneLine(s: string, max: number): string {
  const t = s.replace(/\s+/g, ' ').trim();
  return t.length > max ? `${t.slice(0, max).replace(/\s+\S*$/, '')}…` : t;
}

// How much of the chat to remember. Recent turns are kept in (summarized) detail;
// everything older is collapsed into a one-line recap of the user's questions so the
// agent can still recall "what did I ask earlier" across the whole session — cheaply,
// since questions are short (no answers/CSV/tables re-sent).
const RECENT_MSGS = 8;          // last ~4 exchanges kept in detail
const MAX_OLDER_QS = 12;        // earlier questions to keep for recall

// Build the conversation memory sent with each request.
function buildHistory(msgs: AgentMessage[]): { role: string; content: string }[] {
  const withContent = msgs.filter((m) => m.content && m.content.trim());
  const recent = withContent.slice(-RECENT_MSGS);
  const older = withContent.slice(0, -RECENT_MSGS);
  const out: { role: string; content: string }[] = [];

  // Recap of earlier USER questions (compact) → whole-session recall, tiny cost.
  const olderQs = older
    .filter((m) => m.role === 'user')
    .slice(-MAX_OLDER_QS)
    .map((m) => oneLine(m.content, 80));
  if (olderQs.length) {
    let recap = `Earlier in this chat I asked: ${olderQs.map((q, i) => `(${i + 1}) ${q}`).join('  ')}`;
    if (recap.length > 700) recap = `${recap.slice(0, 700)}…`;
    out.push({ role: 'user', content: recap });
  }

  // Recent turns in detail (assistant answers summarized to keep tokens sane).
  for (const m of recent) {
    out.push({
      role: m.role,
      content: m.role === 'assistant' ? summarizeAnswer(m.content) : oneLine(m.content, 400),
    });
  }
  return out;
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

// ── Web-search result card (favicons + titles + domains, like a research trace) ──

function domainOf(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; }
}
function faviconOf(url: string): string {
  try { return `https://www.google.com/s2/favicons?domain=${new URL(url).hostname}&sz=64`; }
  catch { return ''; }
}

function SearchResultsCard({ search }: { search: SearchPayload }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  return (
    <Box sx={{ mt: 0.5 }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
        <Typography variant="body2" sx={{ color: 'text.primary', fontWeight: 500, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {search.query || 'Web search'}
        </Typography>
        <Typography variant="caption" sx={{ ml: 'auto', color: 'text.disabled', flexShrink: 0 }}>
          {search.results.length} result{search.results.length === 1 ? '' : 's'}
        </Typography>
      </Box>
      <Box
        sx={{
          mt: 0.6, borderRadius: 1.5, overflow: 'hidden',
          border: `1px solid ${alpha(theme.palette.text.primary, isDark ? 0.1 : 0.09)}`,
          bgcolor: isDark ? alpha('#fff', 0.02) : alpha('#000', 0.015),
          maxHeight: 168, overflowY: 'auto',
        }}
      >
        {search.results.map((r, i) => (
          <Box
            key={i}
            component="a"
            href={r.url}
            target="_blank"
            rel="noopener noreferrer"
            sx={{
              display: 'flex', alignItems: 'center', gap: 1, px: 1, py: 0.7,
              textDecoration: 'none', color: 'inherit',
              borderBottom: i < search.results.length - 1 ? `1px solid ${alpha(theme.palette.text.primary, 0.05)}` : 'none',
              '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.06) },
            }}
          >
            <Box
              component="img"
              src={faviconOf(r.url)}
              alt=""
              width={16}
              height={16}
              sx={{ borderRadius: 0.5, flexShrink: 0, bgcolor: alpha(theme.palette.text.primary, 0.06) }}
              onError={(e) => { (e.currentTarget as HTMLImageElement).style.visibility = 'hidden'; }}
            />
            <Typography variant="caption" sx={{ flex: 1, minWidth: 0, color: 'text.primary', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: 12 }}>
              {r.title || r.url}
            </Typography>
            <Typography variant="caption" sx={{ color: 'text.disabled', flexShrink: 0, fontSize: 11, maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {domainOf(r.url)}
            </Typography>
          </Box>
        ))}
      </Box>
    </Box>
  );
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
        mt: 1, p: 1, borderRadius: 2,
        borderColor: alpha(theme.palette.text.primary, isDark ? 0.12 : 0.1),
        bgcolor: alpha(theme.palette.text.primary, isDark ? 0.03 : 0.015),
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
            <Box key={i} sx={{ position: 'relative', pl: 3.25, py: 0.4, minHeight: 20 }}>
              <Box
                sx={{
                  position: 'absolute', left: 0, top: 4, width: 20, height: 20,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  borderRadius: '50%', bgcolor: paperBg,
                }}
              >
                {it.kind === 'thinking'
                  ? <ScheduleRounded sx={{ fontSize: 13, color: theme.palette.text.disabled }} />
                  : it.kind === 'db'
                    ? <StorageRounded sx={{ fontSize: 13, color: theme.palette.primary.main }} />
                    : it.provider === 'web'
                      ? <PublicRounded sx={{ fontSize: 13, color: theme.palette.primary.main }} />
                      : <BuildRounded sx={{ fontSize: 13, color: theme.palette.text.secondary }} />}
              </Box>

              {it.kind === 'thinking' ? (
                // A single flowing thought (Claude-style) — the model's own reasoning.
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.75 }}>
                  <Typography variant="body2" sx={{ color: 'text.secondary', whiteSpace: 'pre-wrap', lineHeight: 1.5, fontSize: 12.5, flex: 1 }}>
                    {(it.detail && it.detail.trim()) || it.title}
                  </Typography>
                  {it.status === 'running' && <StatusMarker status="running" />}
                </Box>
              ) : it.kind === 'db' ? (
                <DbTimelineBlock item={it} />
              ) : it.search && it.search.results.length > 0 ? (
                // Web search → a research-trace card (favicons + titles + domains).
                <SearchResultsCard search={it.search} />
              ) : (
                // Any other tool action (fetch_url, Gmail, Drive, Slack…): clean label + status.
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                    <Typography variant="body2" sx={{ color: 'text.primary', fontWeight: 500, fontSize: 12.5, wordBreak: 'break-word' }}>
                      {it.label || `${it.provider}.${it.action}`}
                    </Typography>
                    <StatusMarker status={it.status} />
                  </Box>
                  {it.status === 'failed' && it.summary && (
                    <Typography variant="caption" sx={{ display: 'block', color: 'error.main', mt: 0.25, wordBreak: 'break-word' }}>
                      {it.summary.slice(0, 200)}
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
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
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
  const [deepResearch, setDeepResearch] = useState(false);
  const [userId, setUserId] = useState('');
  const [confirmReq, setConfirmReq] = useState<ConfirmationRequiredEvent | null>(null);
  const [historyOpen, setHistoryOpen] = useState(true);
  const [leftTab, setLeftTab] = useState<'history' | 'data'>('history');
  const [selectedConnIds, setSelectedConnIds] = useState<string[]>([]);

  const awaitingRef = useRef(false);       // paused mid-loop, waiting on the user
  const sessionIdRef = useRef<string>(''); // persist target across pause/resume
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

  // ── One SSE event handler, shared by the initial run and every resume leg ────
  const handleEvent = useCallback((event: AgentStreamEvent) => {
    switch (event.type) {
      case 'thinking':
        updateAssistant((m) => ({ ...m, timeline: mergeThinking(m.timeline ?? [], event.data) }));
        break;
      case 'action':
        updateAssistant((m) => ({ ...m, timeline: mergeAction(m.timeline ?? [], event.data) }));
        break;
      case 'db_step':
        updateAssistant((m) => ({ ...m, timeline: applyDbStep(m.timeline ?? [], event.data) }));
        break;
      case 'db_substep':
        updateAssistant((m) => ({ ...m, timeline: applyDbSubstep(m.timeline ?? [], event.data) }));
        break;
      case 'db_verification':
        updateAssistant((m) => ({ ...m, timeline: applyDbVerification(m.timeline ?? [], event.data) }));
        break;
      case 'confirmation_required':
        awaitingRef.current = true;        // pause — the modal drives the resume
        setConfirmReq(event.data);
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
        if (event.data.awaiting_confirmation) break;   // paused, not finished
        updateAssistant((m) => ({ ...m, streaming: false, achieved: event.data.achieved }));
        break;
      case 'error':
        updateAssistant((m) => ({ ...m, streaming: false, error: event.data }));
        break;
      default: break;
    }
  }, [updateAssistant, flushDelta, cancelDelta]);

  // ── Drive one SSE leg (initial or resume); finalize unless it paused ─────────
  const runStreamInto = useCallback(
    async (streamFn: (signal: AbortSignal) => Promise<void>) => {
      awaitingRef.current = false;
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await streamFn(controller.signal);
      } catch (err: unknown) {
        const aborted = err instanceof DOMException && err.name === 'AbortError';
        if (aborted) {
          updateAssistant((m) => ({ ...m, streaming: false, content: m.content || '_Stopped._' }));
        } else {
          const msg = err instanceof Error ? err.message : 'Unknown error';
          enqueueSnackbar(`Error: ${msg}`, { variant: 'error' });
          updateAssistant((m) => ({ ...m, streaming: false, error: msg }));
        }
        awaitingRef.current = false;
      } finally {
        cancelDelta();
        abortRef.current = null;
        if (!awaitingRef.current) {
          setIsSending(false);
          saveMessages(sessionIdRef.current, messagesRef.current);
        }
        // else: paused for confirmation — keep the turn open; resolveConfirm resumes it.
      }
    },
    [updateAssistant, enqueueSnackbar, cancelDelta, saveMessages],
  );

  const handleSend = useCallback(
    async (override?: string) => {
      const text = (override || input).trim();
      if (!text || isSending) return;

      if (!override) setInput('');
      const sessionId = useAgentStore.getState().activeId || newSession();
      sessionIdRef.current = sessionId;

      // Memory: only the last 2 turns, answers summarized (see buildHistory) — so
      // Choice-Chip / follow-up context survives without a huge token/context bill.
      const priorHistory = buildHistory(messagesRef.current);

      setIsSending(true);
      setMessages((prev) => [
        ...prev,
        { role: 'user', content: text },
        { role: 'assistant', content: '', timeline: [], streaming: true },
      ]);

      await runStreamInto((signal) =>
        runAgentStream(
          {
            prompt: text, user_id: userId, document_ids: null,
            // Always send the checkbox selection (even []). An empty array means
            // "no database selected" → the agent gets no DB access. See DatabasePanel.
            connection_ids: selectedConnIds,
            session_id: sessionId, history: priorHistory,
            deep_research: deepResearch,
          },
          handleEvent,
          signal,
        ),
      );
    },
    [input, isSending, userId, newSession, runStreamInto, handleEvent, selectedConnIds, deepResearch],
  );

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  // Resolve a paused confirmation: resume the loop with the user's decision and
  // stream the rest of the timeline into the SAME assistant message.
  const resolveConfirm = useCallback(
    async (approved: boolean) => {
      const req = confirmReq;
      if (!req) return;
      setConfirmReq(null);
      await runStreamInto((signal) =>
        resumeAgentStream({ run_id: req.run_id, approved }, handleEvent, signal),
      );
    },
    [confirmReq, runStreamInto, handleEvent],
  );

  return (
    <Box sx={{ display: 'flex', height: '100%', minHeight: 0 }}>
      {historyOpen && (
        <Box
          sx={{
            width: 268, flexShrink: 0, height: '100%', display: 'flex', flexDirection: 'column',
            minHeight: 0, borderRight: `1px solid ${theme.palette.divider}`, pr: 1, mr: 1,
          }}
        >
          <Box sx={{ display: 'flex', gap: 0.5, px: 0.5, pt: 0.5 }}>
            {(['history', 'data'] as const).map((t) => (
              <Chip
                key={t}
                label={t === 'history' ? 'History' : 'Databases'}
                size="small"
                onClick={() => setLeftTab(t)}
                color={leftTab === t ? 'primary' : 'default'}
                variant={leftTab === t ? 'filled' : 'outlined'}
                sx={{ flex: 1, borderRadius: 1 }}
              />
            ))}
          </Box>
          <Box sx={{ flex: 1, minHeight: 0, mt: 0.5 }}>
            {leftTab === 'history' ? (
              <HistoryPanel onPick={loadSession} onNew={newChat} currentId={activeId} />
            ) : (
              <DatabasePanel selectedIds={selectedConnIds} onSelectionChange={setSelectedConnIds} />
            )}
          </Box>
        </Box>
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
            <Typography variant="subtitle1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>Agent</Typography>
            <Typography variant="caption" color="text.secondary">
              Give it a goal — it thinks, acts, checks the result, and keeps going. Watch every step live.
            </Typography>
          </Box>
          {userId && <Chip label={userId} size="small" sx={{ ml: 'auto' }} variant="outlined" />}
        </Box>

        {/* Messages */}
        <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', px: { xs: 1.5, md: 3 } }}>
          <Box sx={{ maxWidth: 820, mx: 'auto', width: '100%' }}>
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

                  {/* The actual DB result (chart + table) — shown in the ANSWER,
                      not buried in the Reasoning box. */}
                  {(() => {
                    const db = lastDbResult(m.timeline);
                    return db ? <DbResultCard item={db} /> : null;
                  })()}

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
        </Box>

        {/* Composer */}
        <Box sx={{ pt: 1.5, maxWidth: 820, mx: 'auto', width: '100%', px: { xs: 1.5, md: 3 } }}>
          {/* Mode toggle: Deep research */}
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mb: 0.75 }}>
            <Tooltip title="Deep research: decomposes your question, searches the web across Tavily + Exa, reads the top pages (Firecrawl), checks for gaps, and answers with citations. Thorough but slower.">
              <Chip
                size="small"
                icon={<TravelExploreRounded sx={{ fontSize: 16 }} />}
                label="Deep research"
                onClick={() => setDeepResearch((v) => !v)}
                color={deepResearch ? 'primary' : 'default'}
                variant={deepResearch ? 'filled' : 'outlined'}
                disabled={isSending}
                sx={{ height: 26 }}
              />
            </Tooltip>
            {deepResearch && (
              <Typography variant="caption" color="text.secondary">
                Multi-round web research with citations — takes longer.
              </Typography>
            )}
          </Box>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField
              fullWidth size="small"
              placeholder={deepResearch ? 'Ask a research question…' : 'Give the agent a goal…'}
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
      </Box>

      {/* Confirm-in-loop modal — fires on a write that requires confirmation.
          Confirm/Cancel resumes the paused loop via POST /agent/confirm. */}
      <ConfirmDialog
        open={!!confirmReq}
        severity="warning"
        title={confirmReq?.kind === 'db' ? 'Confirm database change' : 'Confirm action'}
        message={confirmReq ? buildConfirmMessage(confirmReq) : ''}
        confirmLabel="Confirm & run"
        cancelLabel="Cancel"
        onConfirm={() => void resolveConfirm(true)}
        onCancel={() => void resolveConfirm(false)}
      />
    </Box>
  );
}
