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

import { memo, lazy, Suspense, useCallback, useEffect, useRef, useState, type ElementType } from 'react';
import {
  Box, Paper, Typography, TextField, IconButton, Chip, CircularProgress, Collapse,
  Tooltip, Divider, Dialog, DialogTitle, DialogContent, MenuItem, Menu, Button,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';
import {
  SendRounded, StopRounded, BoltRounded, AutoAwesomeRounded, KeyboardArrowDownRounded,
  ExpandMoreRounded, ExpandLessRounded, CheckCircleRounded, ErrorRounded,
  RadioButtonUncheckedRounded, HistoryRounded, AddRounded,
  DeleteOutlineRounded, ChatBubbleOutlineRounded, AutoGraphRounded, CloseRounded, CheckRounded,
  ImageRounded, TableViewRounded, StorageRounded,
  TravelExploreRounded, CodeRounded, ChatRounded, ViewSidebarRounded, TableChartRounded,
  PsychologyRounded, FactCheckRounded, PublicRounded,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';

import { downloadCsv, downloadChartPng, safeFileName } from '@/utils/exportData';
import MarkdownRenderer from '@/components/common/MarkdownRenderer';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import TrustVerdict from '@/components/database/TrustVerdict';
import type { TrustReport } from '@/stores/useDatabaseStore';
// The agent DB workspace reuses the Database page's building blocks: a connections rail
// (with New Connection), a paginated data grid, and a direct-SQL panel.
import ConnectionList from '@/components/database/ConnectionList';
import DataGrid from '@/components/database/DataGrid';
import QueryPanel from '@/components/database/QueryPanel';
import ConnectionDialog from '@/components/database/ConnectionDialog';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
// Heavy (echarts + echarts-gl) — lazy-loaded. MiniDashboard is the default auto view;
// ChartStudio is the manual "Customize / 3D" builder opened on demand.
const MiniDashboard = lazy(() => import('@/components/database/MiniDashboard'));
const ChartStudio = lazy(() => import('@/components/database/ChartStudio'));
const FullDashboard = lazy(() => import('@/components/database/FullDashboard'));
import type { ChartSpec } from '@/stores/useDatabaseStore';
import { getConnectionStatus } from '@/api/integrations';
import {
  runAgentStream, resumeAgentStream,
  type AgentStreamEvent, type ThinkingEvent, type ActionEvent,
  type DbStepEvent, type DbSubstepEvent, type DbVerificationEvent,
  type ConfirmationRequiredEvent, type SearchPayload,
} from '@/api/agent';
import {
  useAgentStore, type AgentMessage, type TimelineItem, type DashboardPanel,
  type DbTimelineItem, type DbResultPreview, type ModelMode,
} from '@/stores/useAgentStore';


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
  if (ev.type === 'trust' && ev.data && typeof ev.data === 'object')
    return patchDb(timeline, data.parent, { trust: ev.data as TrustReport });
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
    <Paper variant="outlined" sx={{ mt: 1.25, p: 1.25, borderRadius: 2, minWidth: 0, overflow: 'hidden' }}>
      {/* The rich trust verdict is the headline of the answer; it supersedes the
          compact chip when present. */}
      {item.trust && <TrustVerdict report={item.trust} />}
      <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center', flexWrap: 'wrap', mb: 0.75 }}>
        {item.verification && !item.trust && (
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
            label={v === 'table' ? 'Table' : 'Dashboard'}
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
        <Box ref={chartBoxRef} sx={{ position: 'relative' }}>
          <Suspense fallback={<Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}><CircularProgress size={22} /></Box>}>
            <MiniDashboard columns={cols} rows={rows} chart={item.chart!} question={item.question} />
          </Suspense>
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
  if (t.length > 800) t = `${t.slice(0, 800).replace(/\s+\S*$/, '')}…`;
  return t;
}

function oneLine(s: string, max: number): string {
  const t = s.replace(/\s+/g, ' ').trim();
  return t.length > max ? `${t.slice(0, max).replace(/\s+\S*$/, '')}…` : t;
}

// Keep the MOST RECENT assistant answer near-verbatim (tables + detail intact) so a
// follow-up like "send it to Slack", "email that", or "make it a PDF" can act on the
// EXISTING content instead of re-gathering it. Capped so one big answer can't blow the
// context window.
function keepAnswerFull(text: string, max = 24000): string {
  const t = text.trim();
  return t.length > max ? `${t.slice(0, max)}\n…[truncated]` : t;
}

// How much of the chat to remember. Recent turns are kept in (summarized) detail;
// everything older is collapsed into a one-line recap of the user's questions so the
// agent can still recall "what did I ask earlier" across the whole session — cheaply,
// since questions are short (no answers/CSV/tables re-sent).
const RECENT_MSGS = 14;         // last ~7 exchanges kept in detail (big context window now)
const MAX_OLDER_QS = 24;        // earlier questions to keep for whole-session recall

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

  // Index of the LAST assistant answer — kept full so "send it / email that / make a PDF"
  // follow-ups reuse it instead of re-gathering. Older answers stay summarized (token-cheap).
  let lastAssistantIdx = -1;
  for (let i = recent.length - 1; i >= 0; i--) {
    if (recent[i].role === 'assistant') { lastAssistantIdx = i; break; }
  }

  // Recent turns in detail (older assistant answers summarized to keep tokens sane).
  recent.forEach((m, i) => {
    out.push({
      role: m.role,
      content: m.role !== 'assistant'
        ? oneLine(m.content, 400)
        : i === lastAssistantIdx ? keepAnswerFull(m.content) : summarizeAnswer(m.content),
    });
  });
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
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6, mb: 0.5 }}>
        <PublicRounded sx={{ fontSize: 13, color: 'text.disabled' }} />
        <Typography variant="caption" sx={{ color: 'text.disabled', fontWeight: 600, letterSpacing: '.01em' }}>
          Searched the web
        </Typography>
      </Box>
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

// ── Live thinking-process timeline (premium, Claude-style) ───────────────────
// A trace you actually enjoy watching: a shimmering "Thinking" header, a gradient
// rail, pulsing live nodes, colour-coded tool chips, the deterministic plan as a
// checklist card, and the verifier's verdict — each step easing in as it arrives.

const PROVIDER_COLOR: Record<string, string> = {
  web: '#06B6D4', slack: '#E01E5A', gmail: '#EA4335',
  drive: '#F9AB00', docs: '#4285F4', sheets: '#0F9D58',
};

/** Colour-coded chip for a tool call — `provider.action` readable at a glance. */
function ToolChip({ provider, action, status }: { provider: string; action: string; status: string }) {
  const base = PROVIDER_COLOR[provider] ?? '#8B5CF6';
  const failed = status === 'failed';
  const c = failed ? '#EF4444' : base;
  return (
    <Box
      component="span"
      sx={{
        display: 'inline-flex', alignItems: 'center', gap: 0.45, flexShrink: 0,
        px: 0.7, py: 0.2, borderRadius: 1.5,
        border: `1px solid ${alpha(c, 0.4)}`, bgcolor: alpha(c, 0.1), color: c,
        fontFamily: 'ui-monospace, monospace', fontSize: 10.5, fontWeight: 700,
        ...(status === 'running' && {
          animation: 'chipGlow 1.5s ease-in-out infinite',
          '@keyframes chipGlow': { '0%,100%': { opacity: 0.55 }, '50%': { opacity: 1 } },
        }),
      }}
    >
      <Box sx={{ width: 5, height: 5, borderRadius: '50%', bgcolor: 'currentColor' }} />
      {provider}.{action}
    </Box>
  );
}

// Phase → the leading icon: brain for reasoning, globe for a web search, DB for a query,
// sparkle for the plan, a fact-check for the verifier, a tick for finish. Gives each step a
// recognisable identity (Claude-style) instead of a uniform dot.
function iconFor(it: TimelineItem): ElementType {
  if (it.kind === 'db') return StorageRounded;
  if (it.kind === 'action') return it.search ? PublicRounded : BoltRounded;
  switch (it.phase) {
    case 'retrieve': return TravelExploreRounded;
    case 'plan': return AutoAwesomeRounded;
    case 'verify': return FactCheckRounded;
    case 'finish': return CheckCircleRounded;
    case 'give_up': return ErrorRounded;
    default: return PsychologyRounded;   // start / reason / general thinking
  }
}

/** Rail node: a soft pulsing dot while live, the step's phase icon (muted) when done. */
function StepNode({ status, Icon }: { status: string; Icon: ElementType }) {
  const theme = useTheme();
  if (status === 'running') {
    return (
      <Box sx={{ position: 'relative', width: 18, height: 18, display: 'grid', placeItems: 'center' }}>
        <Box sx={{
          position: 'absolute', inset: 0, borderRadius: '50%',
          border: `2px solid ${alpha(theme.palette.primary.main, 0.5)}`,
          animation: 'ringPulse 1.6s ease-out infinite',
          '@keyframes ringPulse': {
            '0%': { transform: 'scale(0.45)', opacity: 1 },
            '100%': { transform: 'scale(1.45)', opacity: 0 },
          },
        }} />
        <Box sx={{ width: 7, height: 7, borderRadius: '50%', bgcolor: 'primary.main' }} />
      </Box>
    );
  }
  if (status === 'failed') return <ErrorRounded sx={{ fontSize: 15, color: 'error.main' }} />;
  const c = Icon === CheckCircleRounded ? alpha(theme.palette.success.main, 0.8) : alpha(theme.palette.text.primary, 0.5);
  return <Icon sx={{ fontSize: 15, color: c }} />;
}

/** The deterministic execution plan → a highlighted checklist card. */
function PlanCard({ title, detail }: { title: string; detail: string }) {
  const theme = useTheme();
  const summary = title.includes('·') ? title.split('·').slice(1).join('·').trim() : '';
  const lines = (detail || '')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l.startsWith('-') || /^\d+\./.test(l));
  return (
    <Box sx={{
      borderRadius: 2, p: 1, mt: 0.1,
      border: `1px solid ${alpha(theme.palette.primary.main, 0.3)}`,
      bgcolor: alpha(theme.palette.primary.main, 0.06),
    }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6, flexWrap: 'wrap', mb: lines.length ? 0.6 : 0 }}>
        <Box component="span" sx={{
          fontSize: 9, fontWeight: 800, letterSpacing: '.12em', px: 0.6, py: 0.2,
          borderRadius: 0.8, color: '#fff', bgcolor: 'primary.main',
        }}>PLAN</Box>
        {summary && (
          <Typography sx={{ fontSize: 11, fontWeight: 700, color: 'primary.main', fontFamily: 'ui-monospace, monospace' }}>
            {summary}
          </Typography>
        )}
      </Box>
      {lines.slice(0, 9).map((l, i) => (
        <Box key={i} sx={{ display: 'flex', gap: 0.7, alignItems: 'flex-start', py: 0.12 }}>
          <Box sx={{ mt: '6px', width: 4, height: 4, borderRadius: '50%', flexShrink: 0,
            bgcolor: alpha(theme.palette.primary.main, 0.65) }} />
          <Typography sx={{ fontSize: 11.5, lineHeight: 1.45, color: 'text.secondary' }}>
            {l.replace(/^-\s*/, '')}
          </Typography>
        </Box>
      ))}
    </Box>
  );
}

/** Verifier verdict → a pass/fail pill. */
function VerdictChip({ title, detail, failed }: { title: string; detail: string; failed: boolean }) {
  const c = failed ? '#F59E0B' : '#10B981';
  return (
    <Box>
      <Box component="span" sx={{
        display: 'inline-flex', alignItems: 'center', gap: 0.5,
        px: 0.8, py: 0.25, borderRadius: 1.5,
        border: `1px solid ${alpha(c, 0.4)}`, bgcolor: alpha(c, 0.12), color: c,
        fontSize: 11, fontWeight: 700,
      }}>
        {failed ? '⚠' : '✓'} {title}
      </Box>
      {failed && detail && (
        <Typography sx={{ display: 'block', mt: 0.35, fontSize: 11, color: 'warning.main', lineHeight: 1.4 }}>
          {detail}
        </Typography>
      )}
    </Box>
  );
}

// A blinking "typing" caret appended to the answer while it streams (Claude/Opus feel).
function StreamCaret() {
  return (
    <Box component="span" sx={{
      display: 'inline-block', width: '2px', height: '1.05em', ml: '2px',
      verticalAlign: 'text-bottom', borderRadius: '1px', bgcolor: 'primary.main',
      animation: 'caretBlink 1s steps(1) infinite',
      '@keyframes caretBlink': { '0%,49%': { opacity: 1 }, '50%,100%': { opacity: 0 } },
    }} />
  );
}

// Shown while the model is composing the answer but hasn't emitted a token yet — a soft
// shimmering "Writing the answer" with three drifting dots.
function WritingIndicator() {
  const theme = useTheme();
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.75, mt: 0.5 }}>
      <AutoAwesomeRounded sx={{
        fontSize: 15, color: 'primary.main',
        animation: 'spark 1.6s ease-in-out infinite',
        '@keyframes spark': { '0%,100%': { opacity: 0.45, transform: 'scale(0.9)' }, '50%': { opacity: 1, transform: 'scale(1.12)' } },
      }} />
      <Typography sx={{
        fontSize: 12.5, fontWeight: 600,
        background: `linear-gradient(90deg, ${theme.palette.text.disabled} 20%, ${theme.palette.primary.main} 50%, ${theme.palette.text.disabled} 80%)`,
        backgroundSize: '200% 100%', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
        animation: 'shimmer 2s linear infinite',
        '@keyframes shimmer': { '0%': { backgroundPosition: '200% 0' }, '100%': { backgroundPosition: '-200% 0' } },
      }}>
        Writing the answer
      </Typography>
      <Box sx={{ display: 'flex', gap: 0.4 }}>
        {[0, 1, 2].map((i) => (
          <Box key={i} sx={{
            width: 4, height: 4, borderRadius: '50%', bgcolor: alpha(theme.palette.primary.main, 0.6),
            animation: 'writeDot 1.2s ease-in-out infinite', animationDelay: `${i * 0.16}s`,
            '@keyframes writeDot': { '0%,60%,100%': { transform: 'translateY(0)', opacity: 0.4 }, '30%': { transform: 'translateY(-4px)', opacity: 1 } },
          }} />
        ))}
      </Box>
    </Box>
  );
}

const ThinkingTimeline = memo(function ThinkingTimeline({ items, streaming }: { items: TimelineItem[]; streaming?: boolean }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [open, setOpen] = useState(!!streaming);
  if (!items.length) return null;

  const toolCount = items.filter((i) => i.kind === 'action' || i.kind === 'db').length;
  const nodeBg = isDark ? '#101216' : '#fff';
  // The current activity — shown as a gray-italic subtitle while thinking (Claude-style).
  const last = items[items.length - 1];
  const currentActivity = last
    ? (last.kind === 'thinking' ? last.title
      : last.kind === 'db' ? (last.question ? `Querying: ${last.question}` : 'Querying the database')
      : (last.label || `${last.provider}.${last.action}`))
    : '';

  return (
    <Paper
      variant="outlined"
      sx={{
        mt: 1, p: 1.15, borderRadius: 2.5,
        borderColor: streaming
          ? alpha(theme.palette.primary.main, 0.35)
          : alpha(theme.palette.text.primary, isDark ? 0.12 : 0.1),
        bgcolor: alpha(theme.palette.text.primary, isDark ? 0.03 : 0.015),
        transition: 'border-color .35s ease',
      }}
    >
      {/* ── Header ── */}
      <Box
        onClick={() => setOpen((o) => !o)}
        sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, cursor: 'pointer', userSelect: 'none' }}
      >
        <AutoAwesomeRounded sx={{
          fontSize: 16, mt: '1px', flexShrink: 0, color: 'primary.main',
          ...(streaming && {
            animation: 'spark 1.6s ease-in-out infinite',
            '@keyframes spark': {
              '0%,100%': { opacity: 0.45, transform: 'scale(0.9)' },
              '50%': { opacity: 1, transform: 'scale(1.1)' },
            },
          }),
        }} />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {streaming ? (
              <Typography sx={{
                fontSize: 12.5, fontWeight: 700,
                background: `linear-gradient(90deg, ${theme.palette.text.disabled} 20%, ${theme.palette.primary.main} 50%, ${theme.palette.text.disabled} 80%)`,
                backgroundSize: '200% 100%',
                WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
                animation: 'shimmer 2s linear infinite',
                '@keyframes shimmer': {
                  '0%': { backgroundPosition: '200% 0' },
                  '100%': { backgroundPosition: '-200% 0' },
                },
              }}>
                Thinking…
              </Typography>
            ) : (
              <Typography variant="caption" sx={{ fontWeight: 600, color: 'text.secondary' }}>
                Reasoning · {items.length} step{items.length === 1 ? '' : 's'}
              </Typography>
            )}
            {toolCount > 0 && (
              <Box component="span" sx={{
                fontSize: 9.5, fontWeight: 700, px: 0.6, py: 0.15, borderRadius: 1,
                color: 'text.secondary', bgcolor: alpha(theme.palette.text.primary, 0.07),
              }}>
                {toolCount} tool{toolCount === 1 ? '' : 's'}
              </Box>
            )}
          </Box>
          {/* Gray-italic "what it's doing right now" line, like Claude's research trace */}
          {streaming && currentActivity && (
            <Typography noWrap sx={{
              fontSize: 12, fontStyle: 'italic', color: 'text.disabled', mt: 0.25,
              maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis',
            }}>
              {currentActivity}
            </Typography>
          )}
        </Box>
        <Box sx={{ display: 'flex', color: 'text.disabled', mt: '1px', flexShrink: 0 }}>
          {open ? <ExpandLessRounded sx={{ fontSize: 18 }} /> : <ExpandMoreRounded sx={{ fontSize: 18 }} />}
        </Box>
      </Box>

      {/* ── Steps ── */}
      <Collapse in={open}>
        <Box sx={{
          position: 'relative', mt: 1,
          '&::before': {
            content: '""', position: 'absolute', left: 9, top: 8, bottom: 8, width: 2, borderRadius: 1,
            background: `linear-gradient(180deg, ${alpha(theme.palette.primary.main, 0.4)}, ${alpha(theme.palette.text.primary, isDark ? 0.1 : 0.08)})`,
          },
        }}>
          {items.map((it, i) => {
            const status = it.kind === 'db'
              ? (it.status === 'awaiting_confirmation' ? 'running' : it.status)
              : it.status;
            const isPlan = it.kind === 'thinking' && it.phase === 'plan';
            const isVerify = it.kind === 'thinking' && it.phase === 'verify';
            return (
              <Box
                key={i}
                sx={{
                  position: 'relative', pl: 3.5, py: 0.45, minHeight: 20,
                  animation: 'stepIn .3s ease-out both',
                  animationDelay: `${Math.min(i, 8) * 28}ms`,
                  '@keyframes stepIn': {
                    from: { opacity: 0, transform: 'translateY(3px)' },
                    to: { opacity: 1, transform: 'none' },
                  },
                }}
              >
                <Box sx={{
                  position: 'absolute', left: 0, top: 3, width: 19, height: 19,
                  display: 'grid', placeItems: 'center', borderRadius: '50%', bgcolor: nodeBg,
                }}>
                  <StepNode status={status} Icon={iconFor(it)} />
                </Box>

                {isPlan ? (
                  <PlanCard title={it.title} detail={it.detail || ''} />
                ) : isVerify ? (
                  <VerdictChip title={it.title} detail={it.detail || ''}
                    failed={/fail/i.test(it.title)} />
                ) : it.kind === 'thinking' ? (
                  <Typography sx={{
                    color: 'text.secondary', whiteSpace: 'pre-wrap',
                    lineHeight: 1.62, fontSize: 13,
                  }}>
                    {(it.detail && it.detail.trim()) || it.title}
                  </Typography>
                ) : it.kind === 'db' ? (
                  <DbTimelineBlock item={it} />
                ) : it.search && it.search.results.length > 0 ? (
                  <SearchResultsCard search={it.search} />
                ) : (
                  <Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6, flexWrap: 'wrap' }}>
                      <ToolChip provider={it.provider} action={it.action} status={it.status} />
                      <Typography sx={{
                        color: 'text.primary', fontWeight: 500, fontSize: 12.5,
                        wordBreak: 'break-word', minWidth: 0,
                      }}>
                        {it.label || ''}
                      </Typography>
                    </Box>
                    {it.status === 'failed' && it.summary && (
                      <Typography variant="caption" sx={{ display: 'block', color: 'error.main', mt: 0.25, wordBreak: 'break-word' }}>
                        {it.summary.slice(0, 200)}
                      </Typography>
                    )}
                  </Box>
                )}
              </Box>
            );
          })}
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

// Left-rail width for the connections / history sidebar.
const LEFT_W = 236;
const RIGHT_MIN_W = 340;
const RIGHT_MAX_W = 760;
const RIGHT_DEFAULT_W = 468;

// Natural-language triggers for the whole-database dashboard (only when a DB is selected).
// Direct: "dashboard", "all the charts", "analyze the whole database".
const DASHBOARD_INTENT =
  /\bdashboards?\b|\ball (of )?(the )?charts?\b|analyz\w*\s+(the\s+)?(whole|entire|full|complete)\s+(data\s?base|db)|full\s+(db\s+)?analysis/i;
// Combined: a request to DELIVER a data artifact (a document / PDF / report to Slack). We
// route these to the dashboard flow — that's where the reliable chart→PDF→Slack pipeline
// lives (the normal agent tries Google Docs, which 403s). e.g. "create a document with the
// product totals and send it to #social", "analyze customer data → Slack as a PDF".
const DELIVER_INTENT = /\b(slack|pdf|documents?|docs?|reports?|files?|export|send|share|post|attach)\b/i;
const DATA_INTENT = /\b(analy[sz]\w*|reports?|insights?|charts?|graphs?|visuali\w*|dashboards?|metrics?|data|totals?|summary|sales|orders?|products?|customers?|revenue|database|records?)\b/i;

function wantsDashboard(text: string): boolean {
  return DASHBOARD_INTENT.test(text) || (DELIVER_INTENT.test(text) && DATA_INTENT.test(text));
}

// "Send the ABOVE / this data / that report to Slack" → a REUSE request. It must NOT rebuild
// the dashboard (re-plan + re-query) — it should take what is already on screen and send it.
// Mirrors the backend wants_reuse; "this/that" only count with a result-noun to avoid firing
// on "sales this month".
const REUSE_RE =
  /\b(above|previous|prior)\b|\b(send|share|post|export|e-?mail|deliver|forward|give)\b[^.?!]{0,24}\b(it|that|the\s+(result|report|answer|data|dashboard|analysis|charts?|table|file)|this\s+(report|data|dashboard|result|analysis|chart|file))\b/i;
// A gather/produce verb means the content is being MADE this turn ("analyze sales and send
// it") → build+send, NOT reuse. Mirrors the backend so routing agrees.
const GATHER_RE =
  /\b(give me|get|find|fetch|search|look up|latest|news|generate|create|make|build|compile|gather|pull|prepare|draft|research|analy[sz]e|summar\w*|list|show|write|produce|calculate|compute|download|retrieve)\b/i;
function isReuseRequest(text: string): boolean {
  const t = text || '';
  return REUSE_RE.test(t) && !GATHER_RE.test(t);
}

export default function Agent() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const bottomRef = useRef<HTMLDivElement>(null);

  const activeId = useAgentStore((s) => s.activeId);
  const newSession = useAgentStore((s) => s.newSession);
  const setActive = useAgentStore((s) => s.setActive);
  const saveMessages = useAgentStore((s) => s.saveMessages);
  const modelModeById = useAgentStore((s) => s.modelModeById);
  const setModelMode = useAgentStore((s) => s.setModelMode);

  // The agent's DB scope = the checkboxes in the connections rail (shared store, like the
  // Database page). ConnectionList drives these; the agent queries only the checked DBs.
  // (New Connection lives in ConnectionList's own "+" button.)
  const selectedConnIds = useDatabaseStore((s) => s.selectedConnectionIds);

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [deepResearch, setDeepResearch] = useState(false);
  // Tool toggles surfaced in the "+" menu. Deep research + web search are request flags;
  // dashboard is a mode that routes the next message to the full-dashboard builder.
  const [webSearch, setWebSearch] = useState(false);
  const [dashboardMode, setDashboardMode] = useState(false);
  const [toolAnchor, setToolAnchor] = useState<null | HTMLElement>(null);
  const activeToolCount = (deepResearch ? 1 : 0) + (webSearch ? 1 : 0) + (dashboardMode ? 1 : 0);
  // Per-session Claude tier selector (Opus / Haiku / Auto). Local state drives the UI;
  // it's synced to the store per session id so switching chats restores the choice.
  const [modelMode, setModelModeLocal] = useState<ModelMode>('auto');
  const [modelAnchor, setModelAnchor] = useState<null | HTMLElement>(null);
  useEffect(() => {
    setModelModeLocal((activeId && modelModeById[activeId]) || 'auto');
  }, [activeId, modelModeById]);
  const MODEL_OPTS: { value: ModelMode; label: string; hint: string }[] = [
    { value: 'auto', label: '⚡ Auto', hint: 'Haiku for simple · Opus for complex' },
    { value: 'opus', label: '🧠 Opus 4.8', hint: 'Deep reasoning, slower' },
    { value: 'haiku', label: '🍃 Haiku 4.5', hint: 'Fast, lighter' },
  ];
  const modelLabel = MODEL_OPTS.find((o) => o.value === modelMode)?.label ?? '⚡ Auto';
  const [userId, setUserId] = useState('');
  const [confirmReq, setConfirmReq] = useState<ConfirmationRequiredEvent | null>(null);
  const [showLeft, setShowLeft] = useState(true);
  const [showRight, setShowRight] = useState(true);
  const [leftTab, setLeftTab] = useState<'connections' | 'history'>('connections');
  const [rightMode, setRightMode] = useState<'chat' | 'sql'>('chat');
  const [rightW, setRightW] = useState(RIGHT_DEFAULT_W);

  // Right-panel drag resizer (mirrors the Database page).
  const dragging = useRef(false);
  const dragX0 = useRef(0);
  const dragW0 = useRef(RIGHT_DEFAULT_W);
  const onDragStart = useCallback((e: React.MouseEvent) => {
    dragging.current = true; dragX0.current = e.clientX; dragW0.current = rightW;
    document.body.style.cursor = 'col-resize'; document.body.style.userSelect = 'none';
    const onMove = (ev: MouseEvent) => {
      if (!dragging.current) return;
      const delta = dragX0.current - ev.clientX;
      setRightW(Math.min(RIGHT_MAX_W, Math.max(RIGHT_MIN_W, dragW0.current + delta)));
    };
    const onUp = () => {
      dragging.current = false; document.body.style.cursor = ''; document.body.style.userSelect = '';
      document.removeEventListener('mousemove', onMove); document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove); document.addEventListener('mouseup', onUp);
  }, [rightW]);

  const awaitingRef = useRef(false);       // paused mid-loop, waiting on the user
  const sessionIdRef = useRef<string>(''); // persist target across pause/resume
  const abortRef = useRef<AbortController | null>(null);
  const messagesRef = useRef<AgentMessage[]>([]);
  useEffect(() => { messagesRef.current = messages; }, [messages]);

  const fetchSessions = useAgentStore((s) => s.fetchSessions);
  const fetchSessionMessages = useAgentStore((s) => s.fetchSessionMessages);
  const loaded = useAgentStore((s) => s.loaded);

  // Fetch sessions from backend on first mount (replaces localStorage hydration).
  useEffect(() => {
    fetchSessions().then(() => {
      const state = useAgentStore.getState();
      if (state.activeId) {
        // Load messages for the active session from SQLite
        state.fetchSessionMessages(state.activeId).then((msgs) => {
          if (msgs.length > 0) setMessages(msgs);
        });
      }
    });
    // Start clean: the DB store is shared with the Database page, so drop any table it
    // left open — the agent must open with the FULL centred chat, not a data view.
    useDatabaseStore.getState().setActiveTable(null);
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
      .catch(() => {});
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
    setActive(id);
    // Load messages from the backend (SQLite) instead of in-memory/localStorage
    const cached = useAgentStore.getState().sessions.find((x) => x.id === id);
    if (cached && cached.messages.length > 0) {
      setMessages(cached.messages);
    } else {
      setMessages([]);
      useAgentStore.getState().fetchSessionMessages(id).then((msgs) => {
        if (msgs.length > 0) setMessages(msgs);
      });
    }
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

      // "Full dashboard" tool mode (from the + menu): route this message straight to the
      // multi-panel dashboard builder for the selected database, instead of a normal answer.
      if (dashboardMode && selectedConnIds.length > 0) {
        if (!override) setInput('');
        openFullDashboard(false);
        return;
      }

      // Whole-database dashboard: if the user asks for charts / a dashboard / to analyze the
      // database (optionally "send to Slack as a PDF") AND a database is selected, render the
      // multi-panel FullDashboard (self-streams verified panels + has the chart→PDF→Slack
      // send flow) instead of the normal single-answer agent run.
      if (selectedConnIds.length > 0 && wantsDashboard(text)) {
        // REUSE ("send the ABOVE / this data to Slack"): do NOT rebuild. If a dashboard is
        // already on screen, just trigger ITS Slack send on the panels it already rendered
        // (flip autoSlack on the existing message → its send flow fires, no re-plan/re-query).
        if (isReuseRequest(text)) {
          let hasDash = false;
          for (let i = messagesRef.current.length - 1; i >= 0; i--) {
            if (messagesRef.current[i].role === 'assistant' && messagesRef.current[i].dashboard) { hasDash = true; break; }
          }
          if (hasDash) {
            if (!override) setInput('');
            setMessages((prev) => {
              let idx = -1;
              for (let i = prev.length - 1; i >= 0; i--) {
                if (prev[i].role === 'assistant' && prev[i].dashboard) { idx = i; break; }
              }
              if (idx < 0) return prev;
              const next = [...prev];
              next[idx] = { ...next[idx], dashboard: { ...next[idx].dashboard!, goal: text, autoSlack: true } };
              return [...next, { role: 'user', content: text }];
            });
            enqueueSnackbar('Sending the dashboard above to Slack — no rebuild', { variant: 'info', autoHideDuration: 3000 });
            return;
          }
          // Reuse, but nothing to reuse as a dashboard → fall through to the normal agent run,
          // which reuses the prior ANSWER via the backend (wants_reuse) instead of rebuilding.
        } else {
          if (!override) setInput('');
          const sid = useAgentStore.getState().activeId || newSession();
          sessionIdRef.current = sid;
          const autoSlack = /\b(slack|send|share|post)\b/i.test(text);
          setMessages((prev) => [
            ...prev,
            { role: 'user', content: text },
            { role: 'assistant', content: '', dashboard: { connectionId: selectedConnIds[0], goal: text, autoSlack } },
          ]);
          return;
        }
      }

      if (!override) setInput('');
      const sessionId = useAgentStore.getState().activeId || newSession();
      sessionIdRef.current = sessionId;
      // Persist the tier for this (possibly just-created) session so it sticks on reopen.
      setModelMode(sessionId, modelMode);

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
            // "no database selected" → the agent gets no DB access. Driven by the
            // Connections rail (ConnectionList → useDatabaseStore.selectedConnectionIds).
            connection_ids: selectedConnIds,
            session_id: sessionId, history: priorHistory,
            deep_research: deepResearch,
            web_search: webSearch,
            model_mode: modelMode,
          },
          handleEvent,
          signal,
        ),
      );
    },
    [input, isSending, userId, newSession, runStreamInto, handleEvent, selectedConnIds, deepResearch, webSearch, dashboardMode, modelMode, setModelMode, enqueueSnackbar],
  );

  // One-click entry to the whole-database dashboard (no phrasing needed). Charts are
  // rendered in the browser, so the PDF→Slack export lives here, not in the server agent.
  const openFullDashboard = useCallback((autoSlack = false) => {
    if (isSending || selectedConnIds.length === 0) return;
    const sid = useAgentStore.getState().activeId || newSession();
    sessionIdRef.current = sid;
    setMessages((prev) => [
      ...prev,
      { role: 'user', content: autoSlack ? '📊 Dashboard → send to Slack' : '📊 Full database dashboard' },
      {
        role: 'assistant', content: '',
        dashboard: { connectionId: selectedConnIds[0], goal: 'a broad executive overview of the whole database', autoSlack },
      },
    ]);
  }, [isSending, selectedConnIds, newSession]);

  // Persist a freshly-built dashboard's panels into its message so reopening from History
  // REPLAYS them instead of re-streaming through the LLM (was burning tokens every reopen).
  // Index-keyed — messages are append-only, so idx stays valid for the dashboard message.
  const persistDashboardPanels = useCallback((idx: number, panels: DashboardPanel[]) => {
    const prev = messagesRef.current;
    const msg = prev[idx];
    if (!msg?.dashboard || msg.dashboard.panels?.length || panels.length === 0) return; // no dash / already saved
    const next = [...prev];
    next[idx] = { ...msg, dashboard: { ...msg.dashboard, panels } };
    setMessages(next);
    if (sessionIdRef.current) saveMessages(sessionIdRef.current, next);
  }, [saveMessages]);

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

  // ── Data-view tabs ──────────────────────────────────────────────────────────
  // The chat owns the centre until you open a table. Opening one (from the rail) adds a
  // closable tab and pushes the chat to the right; closing the last tab gives the chat the
  // full centre back.
  const activeConnectionId = useDatabaseStore((s) => s.activeConnectionId);
  const activeTable = useDatabaseStore((s) => s.activeTable);
  const [dataTabs, setDataTabs] = useState<{ key: string; connId: string; table: string }[]>(() => {
    // Restore open table tabs across a refresh (frontend-only persistence).
    try { return JSON.parse(localStorage.getItem('agent-data-tabs') || '[]'); } catch { return []; }
  });
  useEffect(() => {
    try { localStorage.setItem('agent-data-tabs', JSON.stringify(dataTabs)); } catch { /* ignore quota */ }
  }, [dataTabs]);

  useEffect(() => {
    if (!activeConnectionId || !activeTable) return;
    const key = `${activeConnectionId}:${activeTable}`;
    setDataTabs((prev) => (prev.some((t) => t.key === key)
      ? prev
      : [...prev, { key, connId: activeConnectionId, table: activeTable }]));
  }, [activeConnectionId, activeTable]);

  const activeKey = activeConnectionId && activeTable ? `${activeConnectionId}:${activeTable}` : null;
  const hasData = dataTabs.length > 0;

  // setActiveConnection() clears activeTable, so always set the table right after it.
  const openTab = useCallback((t: { connId: string; table: string }) => {
    const st = useDatabaseStore.getState();
    st.setActiveConnection(t.connId);
    st.setActiveTable(t.table);
  }, []);

  const closeTab = useCallback((key: string) => {
    const st = useDatabaseStore.getState();
    const cur = st.activeConnectionId && st.activeTable ? `${st.activeConnectionId}:${st.activeTable}` : null;
    const next = dataTabs.filter((t) => t.key !== key);
    setDataTabs(next);
    if (key === cur) {
      const last = next[next.length - 1];
      if (last) { st.setActiveConnection(last.connId); st.setActiveTable(last.table); }
      else st.setActiveTable(null);   // last tab closed → chat goes full-width
    }
  }, [dataTabs]);

  const closeAllTabs = useCallback(() => {
    setDataTabs([]);
    useDatabaseStore.getState().setActiveTable(null);
  }, []);

  // The agent chat body (messages + composer) — rendered in the centre, or in the right
  // panel while a data view is open.
  const chatBody = (
    <Box sx={{ flex: 1, minHeight: 0, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
      {/* Messages */}
      <Box sx={{ flex: 1, minHeight: 0, minWidth: 0, overflowY: 'auto', overflowX: 'hidden', px: 1.5, pt: 1.5 }}>
       <Box sx={{ maxWidth: 780, mx: 'auto', width: '100%' }}>
        {messages.length === 0 && (
          <Box sx={{ mt: 2 }}>
            <Typography variant="body2" color="text.secondary">
              Ask about the selected databases, or give the agent a goal.
            </Typography>
          </Box>
        )}

        {messages.map((m, i) => (
          <Box key={i} sx={{ mb: 2, minWidth: 0 }}>
            {m.role === 'user' ? (
              <Paper sx={{ p: 1.25, bgcolor: 'background.default', display: 'inline-block', maxWidth: '90%' }}>
                <Typography variant="body2" sx={{ color: 'text.primary' }}>{m.content}</Typography>
              </Paper>
            ) : m.dashboard ? (
              <Suspense fallback={<Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}><CircularProgress size={22} /></Box>}>
                <FullDashboard
                  connectionId={m.dashboard.connectionId}
                  connectionName={m.dashboard.connectionName}
                  goal={m.dashboard.goal}
                  autoSlack={m.dashboard.autoSlack}
                  initialPanels={m.dashboard.panels}
                  onPanelsReady={(panels) => persistDashboardPanels(i, panels)}
                />
              </Suspense>
            ) : (
              <Box>
                {m.timeline && m.timeline.length > 0 && (
                  <ThinkingTimeline items={m.timeline} streaming={m.streaming} />
                )}
                {m.content && (
                  <Box sx={{ mt: m.timeline && m.timeline.length ? 1.25 : 0, position: 'relative' }}>
                    <MarkdownRenderer content={m.content} />
                    {m.streaming && <StreamCaret />}
                  </Box>
                )}
                {/* Composing (streaming, timeline done, no answer text yet) → animated "writing" */}
                {!m.content && m.streaming && m.timeline && m.timeline.length > 0 && <WritingIndicator />}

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
                        disabled={isSending}
                        sx={{
                          cursor: 'pointer', height: 'auto', py: 0.5,
                          fontWeight: 500,
                          color: 'text.primary',
                          borderColor: alpha(theme.palette.primary.main, 0.45),
                          bgcolor: alpha(theme.palette.primary.main, isDark ? 0.14 : 0.06),
                          '& .MuiChip-label': { whiteSpace: 'normal' },
                          '&:hover': {
                            bgcolor: alpha(theme.palette.primary.main, 0.24),
                            borderColor: theme.palette.primary.main,
                          },
                        }}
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

      {/* Composer — sleek, compact interactive rounded box */}
      <Box sx={{ px: { xs: 1, sm: 1.5 }, pt: 0.75, pb: 1 }}>
        <Box
          sx={{
            maxWidth: 780,
            mx: 'auto',
            border: `1.5px solid ${isDark ? alpha('#fff', 0.12) : alpha('#000', 0.12)}`,
            borderRadius: 3.5,
            bgcolor: isDark ? alpha(theme.palette.background.paper, 0.85) : '#ffffff',
            backdropFilter: 'blur(10px)',
            px: 1.5,
            pt: 1,
            pb: 0.75,
            boxShadow: isDark
              ? '0 2px 12px rgba(0, 0, 0, 0.3)'
              : '0 2px 14px rgba(0, 0, 0, 0.04)',
            transition: 'all 0.2s ease-in-out',
            '&:hover': {
              borderColor: alpha(theme.palette.primary.main, 0.4),
            },
            '&:focus-within': {
              borderColor: theme.palette.primary.main,
              boxShadow: isDark
                ? `0 0 0 3px ${alpha(theme.palette.primary.main, 0.2)}, 0 4px 18px rgba(0, 0, 0, 0.4)`
                : `0 0 0 3px ${alpha(theme.palette.primary.main, 0.12)}, 0 4px 16px ${alpha(theme.palette.primary.main, 0.08)}`,
            },
          }}
        >
          {/* Active Tool Pills — interactive badges with instant remove buttons */}
          {(deepResearch || webSearch || dashboardMode) && (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 0.5, px: 0.25 }}>
              {deepResearch && (
                <Chip
                  size="small"
                  icon={<TravelExploreRounded sx={{ fontSize: '14px !important' }} />}
                  label="Deep Research"
                  onDelete={() => setDeepResearch(false)}
                  sx={{
                    fontWeight: 600, fontSize: '0.74rem', height: 22,
                    bgcolor: alpha(theme.palette.primary.main, 0.12),
                    color: 'primary.main',
                    borderColor: alpha(theme.palette.primary.main, 0.3),
                    '& .MuiChip-deleteIcon': { color: 'primary.main', '&:hover': { color: 'primary.dark' } },
                  }}
                  variant="outlined"
                />
              )}
              {webSearch && (
                <Chip
                  size="small"
                  icon={<PublicRounded sx={{ fontSize: '14px !important' }} />}
                  label="Live Web Search"
                  onDelete={() => setWebSearch(false)}
                  sx={{
                    fontWeight: 600, fontSize: '0.74rem', height: 22,
                    bgcolor: alpha(theme.palette.info.main, 0.12),
                    color: 'info.main',
                    borderColor: alpha(theme.palette.info.main, 0.3),
                    '& .MuiChip-deleteIcon': { color: 'info.main', '&:hover': { color: 'info.dark' } },
                  }}
                  variant="outlined"
                />
              )}
              {dashboardMode && (
                <Chip
                  size="small"
                  icon={<AutoGraphRounded sx={{ fontSize: '14px !important' }} />}
                  label="Full Dashboard"
                  onDelete={() => setDashboardMode(false)}
                  sx={{
                    fontWeight: 600, fontSize: '0.74rem', height: 22,
                    bgcolor: alpha(theme.palette.secondary.main, 0.12),
                    color: 'secondary.main',
                    borderColor: alpha(theme.palette.secondary.main, 0.3),
                    '& .MuiChip-deleteIcon': { color: 'secondary.main', '&:hover': { color: 'secondary.dark' } },
                  }}
                  variant="outlined"
                />
              )}
            </Box>
          )}

          <TextField
            fullWidth
            multiline
            minRows={2}
            maxRows={8}
            variant="standard"
            placeholder={
              deepResearch
                ? 'Ask a research question…'
                : 'Ask your data, or give the agent a goal…'
            }
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void handleSend();
              }
            }}
            disabled={isSending}
            InputProps={{
              disableUnderline: true,
              sx: {
                fontSize: '14.5px',
                lineHeight: 1.5,
                fontWeight: 400,
                px: 0.5,
                py: 0.5,
                color: 'text.primary',
                '& ::placeholder': {
                  opacity: 0.6,
                  fontSize: '14.5px',
                  fontWeight: 400,
                },
              },
            }}
          />

          {/* Control row — left: tools menu · right: model picker + send button */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mt: 0.5, pt: 0.5, borderTop: `1px solid ${alpha(theme.palette.divider, 0.5)}` }}>
            {/* Tools "+" menu button */}
            <Tooltip title="Toggle Agent Tools (Deep research, Web search, Dashboard)">
              <span>
                <IconButton
                  size="small"
                  onClick={(e) => setToolAnchor(e.currentTarget)}
                  disabled={isSending}
                  sx={{
                    height: 30,
                    px: 1,
                    borderRadius: 2,
                    gap: 0.5,
                    color: activeToolCount ? 'primary.main' : 'text.secondary',
                    bgcolor: activeToolCount
                      ? alpha(theme.palette.primary.main, 0.12)
                      : alpha(theme.palette.text.primary, 0.03),
                    border: `1px solid ${
                      activeToolCount
                        ? alpha(theme.palette.primary.main, 0.3)
                        : alpha(theme.palette.divider, 0.6)
                    }`,
                    '&:hover': {
                      bgcolor: activeToolCount
                        ? alpha(theme.palette.primary.main, 0.18)
                        : alpha(theme.palette.text.primary, 0.07),
                    },
                  }}
                >
                  <AddRounded sx={{ fontSize: 16 }} />
                  <Typography sx={{ fontSize: 12, fontWeight: 600 }}>
                    Tools
                  </Typography>
                  {activeToolCount > 0 && (
                    <Box
                      sx={{
                        width: 16, height: 16, borderRadius: '50%',
                        bgcolor: 'primary.main', color: '#fff',
                        fontSize: 10, fontWeight: 700,
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                      }}
                    >
                      {activeToolCount}
                    </Box>
                  )}
                </IconButton>
              </span>
            </Tooltip>

            {/* Instant opening Menu (transitionDuration={0} removes slow animations) */}
            <Menu
              anchorEl={toolAnchor}
              open={Boolean(toolAnchor)}
              onClose={() => setToolAnchor(null)}
              transitionDuration={0}
              anchorOrigin={{ vertical: 'top', horizontal: 'left' }}
              transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}
              slotProps={{ paper: { sx: { mt: -0.5, borderRadius: 2, minWidth: 240, transition: 'none !important' } } }}
            >
              <MenuItem onClick={() => { setDeepResearch((v) => !v); setToolAnchor(null); }} sx={{ gap: 1.25, py: 0.85 }}>
                <TravelExploreRounded sx={{ fontSize: 18, color: deepResearch ? 'primary.main' : 'text.secondary' }} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography sx={{ fontSize: 13, fontWeight: 500 }}>Deep research</Typography>
                  <Typography variant="caption" color="text.secondary">Multi-round web research with citations</Typography>
                </Box>
                {deepResearch && <CheckRounded sx={{ fontSize: 18, color: 'primary.main' }} />}
              </MenuItem>
              <MenuItem onClick={() => { setWebSearch((v) => !v); setToolAnchor(null); }} sx={{ gap: 1.25, py: 0.85 }}>
                <PublicRounded sx={{ fontSize: 18, color: webSearch ? 'primary.main' : 'text.secondary' }} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography sx={{ fontSize: 13, fontWeight: 500 }}>Web search</Typography>
                  <Typography variant="caption" color="text.secondary">Prefer a live web lookup</Typography>
                </Box>
                {webSearch && <CheckRounded sx={{ fontSize: 18, color: 'primary.main' }} />}
              </MenuItem>
              <MenuItem
                onClick={() => { setDashboardMode((v) => !v); setToolAnchor(null); }}
                disabled={selectedConnIds.length === 0}
                sx={{ gap: 1.25, py: 0.85 }}
              >
                <AutoGraphRounded sx={{ fontSize: 18, color: dashboardMode ? 'primary.main' : 'text.secondary' }} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography sx={{ fontSize: 13, fontWeight: 500 }}>Full dashboard</Typography>
                  <Typography variant="caption" color="text.secondary">
                    {selectedConnIds.length === 0 ? 'Select a database first' : 'Build a multi-panel dashboard'}
                  </Typography>
                </Box>
                {dashboardMode && <CheckRounded sx={{ fontSize: 18, color: 'primary.main' }} />}
              </MenuItem>
            </Menu>

            <Box sx={{ flex: 1 }} />

            {/* Model Dropdown — Instant opening Menu */}
            <Tooltip title="AI Model selection — Auto or force specific model">
              <Button
                size="small"
                disableRipple
                onClick={(e) => setModelAnchor(e.currentTarget)}
                endIcon={<KeyboardArrowDownRounded sx={{ fontSize: 16 }} />}
                disabled={isSending}
                sx={{
                  textTransform: 'none',
                  fontWeight: 600,
                  fontSize: 12,
                  color: 'text.secondary',
                  bgcolor: alpha(theme.palette.text.primary, 0.03),
                  border: `1px solid ${alpha(theme.palette.divider, 0.7)}`,
                  px: 1.25,
                  height: 28,
                  borderRadius: 2,
                  transition: 'all 0.18s ease-in-out',
                  '&:hover': {
                    bgcolor: alpha(theme.palette.text.primary, 0.08),
                    color: 'text.primary',
                    borderColor: alpha(theme.palette.primary.main, 0.4),
                  },
                }}
              >
                {modelLabel}
              </Button>
            </Tooltip>
            <Menu
              anchorEl={modelAnchor}
              open={Boolean(modelAnchor)}
              onClose={() => setModelAnchor(null)}
              transitionDuration={0}
              anchorOrigin={{ vertical: 'top', horizontal: 'right' }}
              transformOrigin={{ vertical: 'bottom', horizontal: 'right' }}
              slotProps={{ paper: { sx: { mt: -0.5, borderRadius: 2, minWidth: 210, transition: 'none !important' } } }}
            >
              {MODEL_OPTS.map((o) => (
                <MenuItem
                  key={o.value}
                  selected={modelMode === o.value}
                  onClick={() => {
                    setModelModeLocal(o.value);
                    if (activeId) setModelMode(activeId, o.value);
                    setModelAnchor(null);
                  }}
                  sx={{ py: 0.75, alignItems: 'flex-start', flexDirection: 'column', gap: 0 }}
                >
                  <Typography sx={{ fontSize: 13, fontWeight: 600 }}>{o.label}</Typography>
                  <Typography variant="caption" color="text.secondary">{o.hint}</Typography>
                </MenuItem>
              ))}
            </Menu>

            {/* Send / Stop button */}
            {isSending ? (
              <Tooltip title="Stop agent execution">
                <IconButton
                  size="small"
                  color="error"
                  onClick={handleStop}
                  sx={{
                    width: 36,
                    height: 36,
                    borderRadius: 2.5,
                    bgcolor: alpha(theme.palette.error.main, 0.12),
                    border: `1px solid ${alpha(theme.palette.error.main, 0.3)}`,
                    '&:hover': { bgcolor: alpha(theme.palette.error.main, 0.22) },
                  }}
                >
                  <StopRounded sx={{ fontSize: 18 }} />
                </IconButton>
              </Tooltip>
            ) : (
              <Tooltip title={input.trim() ? "Send prompt (Enter)" : "Type a prompt to send"}>
                <span>
                  <IconButton
                    size="small"
                    onClick={() => void handleSend()}
                    disabled={!input.trim()}
                    sx={{
                      width: 36,
                      height: 36,
                      borderRadius: 2.5,
                      bgcolor: input.trim()
                        ? theme.palette.primary.main
                        : isDark
                        ? alpha('#fff', 0.06)
                        : alpha('#000', 0.06),
                      color: input.trim() ? '#ffffff' : theme.palette.text.disabled,
                      boxShadow: input.trim()
                        ? `0 3px 12px ${alpha(theme.palette.primary.main, 0.4)}`
                        : 'none',
                      transition: 'all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1)',
                      '&:hover': {
                        bgcolor: input.trim() ? theme.palette.primary.dark : undefined,
                        transform: input.trim() ? 'scale(1.08)' : undefined,
                        boxShadow: input.trim()
                          ? `0 4px 16px ${alpha(theme.palette.primary.main, 0.5)}`
                          : 'none',
                      },
                      '&.Mui-disabled': {
                        bgcolor: isDark ? alpha('#fff', 0.05) : alpha('#000', 0.05),
                        color: theme.palette.text.disabled,
                      },
                    }}
                  >
                    <SendRounded sx={{ fontSize: 18, transform: 'rotate(-30deg)', ml: 0.25 }} />
                  </IconButton>
                </span>
              </Tooltip>
            )}
          </Box>
        </Box>
      </Box>
    </Box>
  );

  // The chat pane (header + Chat/SQL body). `centre` = it currently owns the centre column,
  // so it carries the sidebar toggle; otherwise it sits on the right and can be hidden.
  const chatPane = (centre: boolean) => (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, minWidth: 0, flex: 1 }}>
      <Box sx={{
        display: 'flex', alignItems: 'center', gap: 1, px: 1, height: 44, flexShrink: 0,
        borderBottom: `1px solid ${theme.palette.divider}`,
      }}>
        {centre && (
          <Tooltip title={showLeft ? 'Hide sidebar' : 'Show sidebar'}>
            <IconButton size="small" onClick={() => setShowLeft((o) => !o)}><ViewSidebarRounded fontSize="small" /></IconButton>
          </Tooltip>
        )}
        <BoltRounded sx={{ color: theme.palette.primary.main, fontSize: 20 }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>Agent</Typography>
        {centre && userId && <Chip label={userId} size="small" variant="outlined" sx={{ height: 20, fontSize: 10 }} />}
        <Box sx={{ flex: 1 }} />
        <Box sx={{ display: 'flex', p: 0.35, borderRadius: 1.5, bgcolor: alpha(theme.palette.text.primary, isDark ? 0.06 : 0.05) }}>
          {([['chat', 'Chat', ChatRounded], ['sql', 'SQL', CodeRounded]] as const).map(([val, label, Icon]) => {
            const active = rightMode === val;
            return (
              <Box
                key={val} role="button" tabIndex={0}
                onClick={() => setRightMode(val)}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setRightMode(val); } }}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.5, px: 1, py: 0.4, borderRadius: 1, cursor: 'pointer',
                  bgcolor: active ? theme.palette.background.paper : 'transparent',
                  boxShadow: active ? '0 1px 2px rgba(0,0,0,0.18)' : 'none',
                  color: active ? 'text.primary' : 'text.disabled',
                }}
              >
                <Icon sx={{ fontSize: 14 }} />
                <Typography variant="caption" sx={{ fontWeight: active ? 700 : 500 }}>{label}</Typography>
              </Box>
            );
          })}
        </Box>
        {rightMode === 'chat' && (
          <Tooltip title="New chat"><IconButton size="small" onClick={newChat}><AddRounded fontSize="small" /></IconButton></Tooltip>
        )}
        {!centre && (
          <Tooltip title="Hide assistant">
            <IconButton size="small" onClick={() => setShowRight(false)}><CloseRounded fontSize="small" /></IconButton>
          </Tooltip>
        )}
      </Box>
      {rightMode === 'sql' ? <QueryPanel /> : chatBody}
    </Box>
  );

  return (
    <Box sx={{ display: 'flex', height: '100%', minHeight: 0, overflow: 'hidden' }}>
      {/* ── LEFT rail — connections (checkbox scope + New Connection) / chat history ── */}
      {showLeft && (
        <Box sx={{
          width: LEFT_W, flexShrink: 0, height: '100%', display: 'flex', flexDirection: 'column',
          minHeight: 0, borderRight: `1px solid ${theme.palette.divider}`,
        }}>
          <Box sx={{ display: 'flex', gap: 0.5, p: 0.75 }}>
            {(['connections', 'history'] as const).map((t) => (
              <Chip
                key={t}
                label={t === 'connections' ? 'Connections' : 'History'}
                icon={t === 'connections' ? <StorageRounded sx={{ fontSize: 14 }} /> : <HistoryRounded sx={{ fontSize: 14 }} />}
                size="small"
                onClick={() => setLeftTab(t)}
                color={leftTab === t ? 'primary' : 'default'}
                variant={leftTab === t ? 'filled' : 'outlined'}
                sx={{ flex: 1, borderRadius: 1 }}
              />
            ))}
          </Box>
          <Box sx={{ flex: 1, minHeight: 0, overflow: 'hidden' }}>
            {leftTab === 'connections'
              ? <ConnectionList />
              : <HistoryPanel onPick={loadSession} onNew={newChat} currentId={activeId} />}
          </Box>
        </Box>
      )}

      {/* ── CENTER — the CHAT owns the centre until a table is opened; then the tabbed
             data view takes it and the chat moves to the right panel. ── */}
      <Box sx={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', minHeight: 0, overflow: 'hidden' }}>
        {hasData ? (
          <>
            {/* Workspace toolbar */}
            <Box sx={{
              display: 'flex', alignItems: 'center', gap: 1, px: 1, height: 44, flexShrink: 0,
              borderBottom: `1px solid ${theme.palette.divider}`,
            }}>
              <Tooltip title={showLeft ? 'Hide sidebar' : 'Show sidebar'}>
                <IconButton size="small" onClick={() => setShowLeft((o) => !o)}><ViewSidebarRounded fontSize="small" /></IconButton>
              </Tooltip>
              <StorageRounded sx={{ fontSize: 18, color: theme.palette.primary.main }} />
              <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>Data view</Typography>
              {selectedConnIds.length > 0 && (
                <Chip size="small" label={`${selectedConnIds.length} in agent scope`}
                  sx={{ height: 20, fontSize: 10.5, fontWeight: 600, bgcolor: alpha('#22C55E', 0.12), color: '#16A34A' }} />
              )}
              <Box sx={{ flex: 1 }} />
              <Tooltip title="Close all tabs (back to full chat)">
                <IconButton size="small" onClick={closeAllTabs}><CloseRounded fontSize="small" /></IconButton>
              </Tooltip>
              {!showRight && (
                <Tooltip title="Show assistant">
                  <IconButton size="small" onClick={() => setShowRight(true)}><ChatRounded fontSize="small" /></IconButton>
                </Tooltip>
              )}
            </Box>

            {/* Tab bar — one closable tab per opened table (VS Code style) */}
            <Box sx={{
              display: 'flex', alignItems: 'stretch', flexShrink: 0, overflowX: 'auto',
              bgcolor: isDark ? '#0D1117' : '#F0F2F5',
              borderBottom: `1px solid ${theme.palette.divider}`,
              '&::-webkit-scrollbar': { height: 0 },
            }}>
              {dataTabs.map((t) => {
                const active = t.key === activeKey;
                return (
                  <Box
                    key={t.key}
                    onClick={() => openTab(t)}
                    sx={{
                      display: 'flex', alignItems: 'center', gap: 0.6, px: 1.25, py: 0.5,
                      minWidth: 0, maxWidth: 190, cursor: 'pointer',
                      bgcolor: active ? (isDark ? '#161B22' : '#FFFFFF') : 'transparent',
                      borderTop: `2px solid ${active ? theme.palette.primary.main : 'transparent'}`,
                      borderRight: `1px solid ${theme.palette.divider}`,
                      transition: 'background .1s',
                      '&:hover': {
                        bgcolor: active ? (isDark ? '#161B22' : '#FFFFFF') : alpha(theme.palette.text.primary, 0.04),
                      },
                      '&:hover .tab-close': { opacity: 1 },
                    }}
                  >
                    <TableChartRounded sx={{ fontSize: 13, flexShrink: 0, color: active ? 'primary.main' : 'text.disabled' }} />
                    <Typography sx={{
                      fontSize: '0.72rem', fontWeight: active ? 600 : 400, flex: 1, minWidth: 0,
                      color: active ? 'text.primary' : 'text.secondary',
                      fontFamily: 'ui-monospace, monospace',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    }}>
                      {t.table}
                    </Typography>
                    <IconButton
                      className="tab-close" size="small"
                      onClick={(e) => { e.stopPropagation(); closeTab(t.key); }}
                      sx={{
                        p: 0.15, flexShrink: 0, opacity: active ? 0.6 : 0, transition: 'opacity .1s',
                        color: 'text.disabled', '&:hover': { color: 'error.main', opacity: 1 },
                      }}
                    >
                      <CloseRounded sx={{ fontSize: 12 }} />
                    </IconButton>
                  </Box>
                );
              })}
            </Box>

            <Box sx={{ flex: 1, minHeight: 0, overflow: 'hidden' }}>
              <DataGrid />
            </Box>
          </>
        ) : (
          chatPane(true)   // no table open → the chat gets the full centre
        )}
      </Box>

      {/* ── Resizer + RIGHT panel — the chat only moves aside while a data view is open ── */}
      {hasData && showRight && (
        <>
          <Box
            role="separator" aria-orientation="vertical" onMouseDown={onDragStart}
            sx={{
              width: 5, flexShrink: 0, cursor: 'col-resize', borderLeft: `1px solid ${theme.palette.divider}`,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.12) },
            }}
          >
            <Box sx={{ width: 2, height: 24, borderRadius: 1, bgcolor: alpha(theme.palette.text.primary, 0.15) }} />
          </Box>

          <Box sx={{
            width: rightW, flexShrink: 0, height: '100%', display: 'flex', flexDirection: 'column',
            minHeight: 0, bgcolor: theme.palette.background.paper,
          }}>
            {chatPane(false)}
          </Box>
        </>
      )}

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

      {/* New Connection dialog (opened from the rail or the workspace toolbar). */}
      <ConnectionDialog />
    </Box>
  );
}
