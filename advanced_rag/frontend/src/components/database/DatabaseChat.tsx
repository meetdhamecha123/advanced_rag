/**
 * DatabaseChat — Premium AI chat panel.
 * Perplexity/Claude-inspired: compact input bar, markdown rendering,
 * animated thinking steps, SQL blocks, result tables.
 */

import { useState, useRef, useEffect, useCallback, lazy, Suspense } from 'react';
import {
  Box, Typography, alpha, CircularProgress, Chip,
  IconButton, Tooltip, Collapse, Button, TextField,
  Dialog, DialogTitle, DialogContent,
} from '@mui/material';
import {
  ArrowUp, Bot, RotateCcw, ChevronDown, ChevronUp,
  Copy, Trash2, Sparkles, ShieldAlert, Check, X, Edit3, AlertTriangle,
  BarChart3, Table2, History as HistoryIcon, Download,
} from 'lucide-react';
import { useTheme } from '@mui/material/styles';
import type { Theme } from '@mui/material/styles';
import { useDatabaseStore, type ChatMessage, type ThinkingStep, type IntentData, type SafetyAnalysisData, type ChartSpec, type ChartType, type LocateData } from '@/stores/useDatabaseStore';
import { databaseApi, type HistoryItem } from '@/api/database';
import { useSnackbar } from 'notistack';
import ChartView from './ChartView';
// Heavy (echarts + echarts-gl) — only loaded when the user opens the Chart Studio.
const ChartStudio = lazy(() => import('./ChartStudio'));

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

  const isTableRow = (line: string) => line.trim().startsWith('|') && line.trim().endsWith('|');
  const isSepRow = (line: string) => /^\|[-| :]+\|$/.test(line.trim());
  const parseRow = (l: string) =>
    l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());

  // Group lines into table-blocks and plain lines
  const lines = text.split('\n');
  type Block = { type: 'table'; lines: string[] } | { type: 'line'; line: string };
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    if (isTableRow(lines[i])) {
      const tbl: string[] = [];
      while (i < lines.length && isTableRow(lines[i])) tbl.push(lines[i++]);
      blocks.push({ type: 'table', lines: tbl });
    } else {
      blocks.push({ type: 'line', line: lines[i++] });
    }
  }

  return (
    <Box>
      {blocks.map((block, bi) => {
        if (block.type === 'table') {
          const dataRows = block.lines.filter(l => !isSepRow(l));
          if (dataRows.length === 0) return null;
          const [headerRow, ...bodyRows] = dataRows;
          const headers = parseRow(headerRow);
          return (
            <Box key={bi} sx={{ overflowX: 'auto', my: 1.25 }}>
              <Box
                component="table"
                sx={{
                  width: '100%', borderCollapse: 'collapse',
                  fontSize: 12, lineHeight: 1.55,
                  border: `1px solid ${isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'}`,
                  borderRadius: '6px', overflow: 'hidden',
                }}
              >
                <Box component="thead">
                  <Box component="tr">
                    {headers.map((h, hi) => (
                      <Box key={hi} component="th" sx={{
                        px: 1.25, py: 0.6, textAlign: 'left', fontWeight: 700,
                        bgcolor: isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.05)',
                        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)'}`,
                        whiteSpace: 'nowrap', color: 'text.primary',
                      }}>
                        {inline(h, bi * 1000 + hi)}
                      </Box>
                    ))}
                  </Box>
                </Box>
                <Box component="tbody">
                  {bodyRows.map((row, ri) => {
                    const cells = parseRow(row);
                    return (
                      <Box key={ri} component="tr" sx={{
                        '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.025)' },
                        '&:last-child td': { borderBottom: 'none' },
                      }}>
                        {cells.map((cell, ci) => (
                          <Box key={ci} component="td" sx={{
                            px: 1.25, py: 0.5,
                            borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)'}`,
                            color: 'text.primary', verticalAlign: 'top',
                          }}>
                            {inline(cell, bi * 10000 + ri * 100 + ci)}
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

        // Plain line
        const line = block.line;
        const isBullet = /^[-*•]\s+/.test(line);
        const isH2 = /^##\s+/.test(line);
        const isH3 = /^###\s+/.test(line);
        const clean = isBullet ? line.replace(/^[-*•]\s+/, '') : isH2 ? line.replace(/^##\s+/, '') : isH3 ? line.replace(/^###\s+/, '') : line;
        if (isH2) return <Typography key={bi} variant="subtitle2" fontWeight={700} sx={{ mt: 1.5, mb: 0.5, fontSize: 12.5 }}>{inline(clean, bi)}</Typography>;
        if (isH3) return <Typography key={bi} variant="body2" fontWeight={700} sx={{ mt: 1, mb: 0.25, fontSize: 12 }}>{inline(clean, bi)}</Typography>;
        if (isBullet) return (
          <Box key={bi} sx={{ display: 'flex', gap: 0.75, mb: 0.4, alignItems: 'flex-start' }}>
            <Box sx={{ width: 4, height: 4, borderRadius: '50%', flexShrink: 0, mt: '7px', bgcolor: alpha(theme.palette.primary.main, 0.7) }} />
            <Typography variant="body2" sx={{ fontSize: 13, lineHeight: 1.7 }}>{inline(clean, bi)}</Typography>
          </Box>
        );
        if (!clean.trim()) return <Box key={bi} sx={{ height: 5 }} />;
        return <Typography key={bi} variant="body2" sx={{ fontSize: 13, lineHeight: 1.75, mb: 0.2 }}>{inline(clean, bi)}</Typography>;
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

// ── Result View (Chart / Table toggle) ─────────────────────────────────────────
function ToggleBtn({
  active, onClick, icon, label, theme,
}: { active: boolean; onClick: () => void; icon: React.ReactNode; label: string; theme: Theme }) {
  return (
    <Box
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(); } }}
      sx={{
        display: 'flex', alignItems: 'center', gap: 0.5, px: 0.9, height: 22,
        borderRadius: '6px', cursor: 'pointer', userSelect: 'none', outline: 'none',
        color: active ? theme.palette.primary.main : 'text.secondary',
        bgcolor: active ? alpha(theme.palette.primary.main, 0.1) : 'transparent',
        border: `1px solid ${active ? alpha(theme.palette.primary.main, 0.3) : 'transparent'}`,
        transition: 'all 0.12s',
        '&:hover': { bgcolor: alpha(theme.palette.primary.main, active ? 0.12 : 0.05) },
        '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
      }}
    >
      {icon}
      <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600 }}>{label}</Typography>
    </Box>
  );
}

// F3 — trigger a browser download for a server export URL (Content-Disposition
// attachment makes the browser save rather than navigate).
function triggerDownload(url: string) {
  const a = document.createElement('a');
  a.href = url;
  a.rel = 'noopener';
  a.click();
}

// F3 — client-side CSV of an in-memory result block (no query_id needed; instant).
function downloadResultCsv(results: ChatMessage['results']) {
  if (!results) return;
  const esc = (v: unknown) => {
    if (v === null || v === undefined) return '';
    const s = String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const lines = [results.columns.map(esc).join(',')];
  for (const r of results.rows) lines.push(r.map(esc).join(','));
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'result.csv';
  a.click();
  URL.revokeObjectURL(url);
}

function CsvBtn({ results, theme }: { results: ChatMessage['results']; theme: Theme }) {
  if (!results || !results.rows?.length) return null;
  return (
    <Box
      role="button"
      tabIndex={0}
      onClick={() => downloadResultCsv(results)}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); downloadResultCsv(results); } }}
      sx={{
        display: 'flex', alignItems: 'center', gap: 0.4, px: 0.9, height: 22,
        borderRadius: '6px', cursor: 'pointer', userSelect: 'none', outline: 'none',
        color: 'text.secondary', border: '1px solid transparent',
        '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.05), color: 'primary.main' },
        '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
      }}
    >
      <Download size={12} />
      <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600 }}>CSV</Typography>
    </Box>
  );
}

// F5 — grouped cross-table value-locator hits.
function LocateView({ locate }: { locate: LocateData }) {
  const theme = useTheme();
  if (!locate.groups?.length) return null;
  return (
    <Box sx={{ my: 1.25, display: 'flex', flexDirection: 'column', gap: 1.25 }}>
      {locate.groups.map((g, i) => (
        <Box key={`${g.connection_id}-${g.table}-${i}`}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.5, flexWrap: 'wrap' }}>
            <Typography variant="caption" sx={{ fontSize: 12, fontWeight: 700, color: 'text.primary' }}>
              {g.table}
            </Typography>
            {g.columns.map((c) => (
              <Box key={c} sx={{
                px: 0.7, height: 18, display: 'flex', alignItems: 'center', borderRadius: '5px',
                bgcolor: alpha(theme.palette.primary.main, 0.1),
                border: `1px solid ${alpha(theme.palette.primary.main, 0.25)}`,
              }}>
                <Typography variant="caption" sx={{ fontSize: 9.5, fontWeight: 600, color: 'primary.main' }}>{c}</Typography>
              </Box>
            ))}
            <Typography variant="caption" sx={{ fontSize: 10, color: 'text.disabled' }}>
              {g.rowcount} row(s)
            </Typography>
          </Box>
          <ResultTable results={{ columns: g.result.columns, rows: g.result.rows, row_count: g.rowcount }} />
        </Box>
      ))}
    </Box>
  );
}

function ResultView({ results, chart }: { results: ChatMessage['results']; chart?: ChartSpec }) {
  const theme = useTheme();
  const hasChart = !!chart && chart.type !== 'none' && chart.type !== 'table'
    && !!results && Array.isArray(results.rows) && results.rows.length > 0;
  const [mode, setMode] = useState<'chart' | 'table'>('table');
  const [activeType, setActiveType] = useState<ChartType | undefined>(undefined);
  const [studioOpen, setStudioOpen] = useState(false);

  // When a real chart spec arrives, default to the chart view (runs once per spec).
  useEffect(() => {
    if (hasChart && chart) {
      setActiveType(chart.type);
      setMode('chart');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chart?.type]);

  if (!results) return null;

  const studioDialog = (
    <Dialog open={studioOpen} onClose={() => setStudioOpen(false)} maxWidth="lg" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1.25 }}>
        <Sparkles size={16} />
        <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>Chart Studio</Typography>
        <IconButton size="small" onClick={() => setStudioOpen(false)} sx={{ ml: 'auto' }}><X size={16} /></IconButton>
      </DialogTitle>
      <DialogContent dividers>
        <Suspense fallback={<Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress /></Box>}>
          <ChartStudio columns={results.columns} rows={results.rows} height={480} />
        </Suspense>
      </DialogContent>
    </Dialog>
  );

  if (!hasChart || !chart) return (
    <Box sx={{ my: 1.25 }}>
      {!!results.rows?.length && (
        <Box sx={{ display: 'flex', mb: 0.5, gap: 0.6 }}>
          <CsvBtn results={results} theme={theme} />
          <ToggleBtn active={false} onClick={() => setStudioOpen(true)} icon={<Sparkles size={12} />} label="Studio" theme={theme} />
        </Box>
      )}
      <ResultTable results={results} />
      {studioDialog}
    </Box>
  );

  const altTypes: ChartType[] = (chart.options ?? [])
    .filter((o) => o !== 'none' && o !== 'table');
  const typeOptions = altTypes.includes(chart.type) ? altTypes : [chart.type, ...altTypes];

  return (
    <Box sx={{ my: 1.25 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6, mb: 0.75, flexWrap: 'wrap' }}>
        <ToggleBtn active={mode === 'chart'} onClick={() => setMode('chart')} icon={<BarChart3 size={12} />} label="Chart" theme={theme} />
        <ToggleBtn active={mode === 'table'} onClick={() => setMode('table')} icon={<Table2 size={12} />} label="Table" theme={theme} />
        <ToggleBtn active={false} onClick={() => setStudioOpen(true)} icon={<Sparkles size={12} />} label="Studio" theme={theme} />
        <CsvBtn results={results} theme={theme} />
        {mode === 'chart' && typeOptions.length > 1 && (
          <Box sx={{ display: 'flex', gap: 0.4, ml: 0.75, flexWrap: 'wrap' }}>
            {typeOptions.map((o) => (
              <Box
                key={o}
                role="button"
                tabIndex={0}
                onClick={() => setActiveType(o)}
                onKeyDown={(e) => { if (e.key === 'Enter') setActiveType(o); }}
                sx={{
                  px: 0.7, height: 20, display: 'flex', alignItems: 'center',
                  borderRadius: '5px', cursor: 'pointer', userSelect: 'none', outline: 'none',
                  fontSize: 9.5, fontWeight: 600, textTransform: 'capitalize',
                  color: activeType === o ? 'primary.main' : 'text.disabled',
                  bgcolor: activeType === o ? alpha(theme.palette.primary.main, 0.08) : 'transparent',
                  border: `1px solid ${activeType === o ? alpha(theme.palette.primary.main, 0.25) : (theme.palette.mode === 'dark' ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)')}`,
                  '&:hover': { color: 'text.secondary', borderColor: alpha(theme.palette.primary.main, 0.3) },
                }}
              >
                {o}
              </Box>
            ))}
          </Box>
        )}
      </Box>
      {mode === 'chart'
        ? <ChartView spec={chart} columns={results.columns} rows={results.rows} typeOverride={activeType} />
        : <ResultTable results={results} />}
      {studioDialog}
    </Box>
  );
}

// ── Typing Animation ────────────────────────────────────────────────────────────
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

// ── Intent Badge ───────────────────────────────────────────────────────────────
function IntentBadge({ intent }: { intent: IntentData }) {
  const colorMap: Record<string, string> = {
    READ: '#22C55E',
    DML: '#F59E0B',
    DDL: '#F97316',
    ADMIN: '#EF4444',
  };
  const color = colorMap[intent.intent] || '#6B7280';

  return (
    <Box sx={{ display: 'flex', gap: 0.75, alignItems: 'center', mb: 1 }}>
      <Box sx={{
        px: 1, py: 0.3, borderRadius: '6px',
        bgcolor: alpha(color, 0.1),
        border: `1px solid ${alpha(color, 0.3)}`,
      }}>
        <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 700, color, letterSpacing: 0.5 }}>
          {intent.intent}/{intent.operation}
        </Typography>
      </Box>
      {intent.risk_level !== 'safe' && (
        <Box sx={{
          px: 0.75, py: 0.2, borderRadius: '5px',
          bgcolor: alpha(color, 0.06),
        }}>
          <Typography variant="caption" sx={{ fontSize: 10, fontWeight: 600, color }}>
            Risk: {intent.risk_level}
          </Typography>
        </Box>
      )}
      {intent.summary && (
        <Typography variant="caption" sx={{ fontSize: 11, color: 'text.secondary', fontStyle: 'italic' }}>
          {intent.summary}
        </Typography>
      )}
    </Box>
  );
}

// ── Safety Analysis Panel ─────────────────────────────────────────────────────
function SafetyPanel({ safety }: { safety: SafetyAnalysisData }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isHigh = safety.risk_level === 'high' || safety.risk_level === 'critical';
  const borderColor = isHigh ? '#EF4444' : '#F59E0B';

  return (
    <Box sx={{
      my: 1, p: 1.25, borderRadius: '8px',
      bgcolor: alpha(borderColor, 0.04),
      border: `1px solid ${alpha(borderColor, 0.25)}`,
    }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.75 }}>
        <ShieldAlert size={14} style={{ color: borderColor }} />
        <Typography variant="caption" sx={{ fontWeight: 700, fontSize: 11, color: borderColor }}>
          Safety Analysis
        </Typography>
      </Box>
      <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', mb: safety.warnings.length ? 0.75 : 0 }}>
        <Typography variant="caption" sx={{ fontSize: 11, color: 'text.secondary' }}>
          Operation: <strong>{safety.operation}</strong>
        </Typography>
        {safety.target_tables.length > 0 && (
          <Typography variant="caption" sx={{ fontSize: 11, color: 'text.secondary' }}>
            Table: <strong>{safety.target_tables.join(', ')}</strong>
          </Typography>
        )}
        {safety.estimated_affected_rows !== null && (
          <Typography variant="caption" sx={{ fontSize: 11, color: 'text.secondary' }}>
            Est. rows: <strong>{safety.estimated_affected_rows}</strong>
          </Typography>
        )}
      </Box>
      {safety.warnings.map((w, i) => (
        <Typography key={i} variant="caption" sx={{
          fontSize: 11, color: isHigh ? '#EF4444' : '#F59E0B',
          display: 'block', lineHeight: 1.6,
        }}>
          {w}
        </Typography>
      ))}
    </Box>
  );
}

// ── Confirmation Bar ─────────────────────────────────────────────────────────
function ConfirmationBar({ msg }: { msg: ChatMessage }) {
  const theme = useTheme();
  const { enqueueSnackbar } = useSnackbar();
  const { updateMessageById } = useDatabaseStore();
  const [typedConfirm, setTypedConfirm] = useState('');
  const [editing, setEditing] = useState(false);
  const [editedSql, setEditedSql] = useState(msg.sql || '');
  const [executing, setExecuting] = useState(false);

  if (!msg.confirmation_id || msg.confirmation_status === 'approved' || msg.confirmation_status === 'rejected') {
    return null;
  }

  const needsTyped = msg.requires_typed_confirmation;
  const typedWord = msg.intent?.operation === 'DELETE' ? 'DELETE'
    : msg.intent?.operation === 'DROP TABLE' ? 'DROP'
    : msg.intent?.operation === 'TRUNCATE' ? 'TRUNCATE'
    : '';
  const canExecute = !needsTyped || typedConfirm.toUpperCase() === typedWord;

  const handleExecute = async () => {
    setExecuting(true);
    try {
      const result = await databaseApi.confirmQuery(
        msg.confirmation_id!,
        editing ? 'edit' : 'execute',
        editing ? editedSql : undefined,
        // Echo SQL + connections so the op still runs if server pending was lost.
        editing ? editedSql : msg.sql,
        useDatabaseStore.getState().selectedConnectionIds,
      );
      if (result.success) {
        updateMessageById(msg.id, {
          confirmation_status: 'approved',
          content: result.answer || 'Operation completed successfully.',
          results: result.results ? {
            columns: result.results.columns,
            rows: result.results.rows,
            row_count: result.results.row_count,
            execution_time_ms: result.results.execution_time_ms,
            is_write: true,
          } : undefined,
          loading: false,
        });
        enqueueSnackbar('Operation executed successfully', { variant: 'success' });
        // Auto-refresh schemas so sidebar row counts update immediately
        const connIds = useDatabaseStore.getState().selectedConnectionIds;
        connIds.forEach((cid) => {
          databaseApi.getSchema(cid)
            .then((s) => useDatabaseStore.getState().setSchema(cid, s))
            .catch(() => {});
        });
      } else {
        updateMessageById(msg.id, {
          error: result.error || 'Execution failed',
          loading: false,
        });
      }
    } catch (e) {
      updateMessageById(msg.id, { error: (e as Error).message, loading: false });
    } finally {
      setExecuting(false);
    }
  };

  const handleCancel = async () => {
    try {
      await databaseApi.confirmQuery(msg.confirmation_id!, 'cancel');
    } catch { /* ignore */ }
    updateMessageById(msg.id, {
      confirmation_status: 'rejected',
      content: 'Operation cancelled.',
      loading: false,
    });
  };

  return (
    <Box sx={{ my: 1.25 }}>
      {/* Danger warning for destructive ops */}
      {needsTyped && (
        <Box sx={{
          mb: 1, p: 1, borderRadius: '8px',
          bgcolor: alpha('#EF4444', 0.06),
          border: `1px solid ${alpha('#EF4444', 0.2)}`,
          display: 'flex', alignItems: 'center', gap: 1,
        }}>
          <AlertTriangle size={16} style={{ color: '#EF4444', flexShrink: 0 }} />
          <Box>
            <Typography variant="caption" sx={{ fontSize: 11, fontWeight: 600, color: '#EF4444' }}>
              Dangerous Operation
            </Typography>
            <Typography variant="caption" sx={{ fontSize: 11, color: 'text.secondary', display: 'block' }}>
              Type <strong>{typedWord}</strong> below to confirm
            </Typography>
          </Box>
        </Box>
      )}

      {/* Typed confirmation input */}
      {needsTyped && (
        <TextField
          size="small"
          placeholder={`Type ${typedWord} to confirm`}
          value={typedConfirm}
          onChange={(e) => setTypedConfirm(e.target.value)}
          sx={{ mb: 1, width: '100%' }}
          inputProps={{ style: { fontSize: 13, fontFamily: 'monospace' } }}
        />
      )}

      {/* Edit SQL toggle */}
      {editing && (
        <TextField
          size="small"
          multiline
          minRows={2}
          maxRows={6}
          value={editedSql}
          onChange={(e) => setEditedSql(e.target.value)}
          sx={{ mb: 1, width: '100%' }}
          inputProps={{ style: { fontSize: 12, fontFamily: "'JetBrains Mono', monospace" } }}
        />
      )}

      {/* Action buttons */}
      <Box sx={{ display: 'flex', gap: 1 }}>
        <Button
          size="small"
          variant="contained"
          disabled={!canExecute || executing}
          onClick={handleExecute}
          startIcon={executing ? <CircularProgress size={12} /> : <Check size={14} />}
          sx={{
            textTransform: 'none', fontSize: 12, fontWeight: 600,
            bgcolor: '#22C55E', '&:hover': { bgcolor: '#16A34A' },
            borderRadius: '8px', px: 2,
          }}
        >
          Execute
        </Button>
        <Button
          size="small"
          variant="outlined"
          onClick={handleCancel}
          startIcon={<X size={14} />}
          sx={{
            textTransform: 'none', fontSize: 12, fontWeight: 600,
            borderColor: alpha('#EF4444', 0.4), color: '#EF4444',
            '&:hover': { borderColor: '#EF4444', bgcolor: alpha('#EF4444', 0.04) },
            borderRadius: '8px', px: 2,
          }}
        >
          Cancel
        </Button>
        <Button
          size="small"
          variant="outlined"
          onClick={() => setEditing(!editing)}
          startIcon={<Edit3 size={14} />}
          sx={{
            textTransform: 'none', fontSize: 12, fontWeight: 600,
            borderColor: alpha(theme.palette.primary.main, 0.3),
            borderRadius: '8px', px: 2,
          }}
        >
          {editing ? 'Hide Editor' : 'Edit SQL'}
        </Button>
      </Box>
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
        {msg.intent && <IntentBadge intent={msg.intent} />}
        {msg.thinking && msg.thinking.length > 0 && <Thinking steps={msg.thinking} />}
        {msg.sql && <SQLBlock sql={msg.sql} />}
        {msg.safety_analysis && <SafetyPanel safety={msg.safety_analysis} />}
        {msg.confirmation_id && msg.confirmation_status === 'pending' && (
          <ConfirmationBar msg={msg} />
        )}
        {msg.locate && <LocateView locate={msg.locate} />}
        {msg.results && <ResultView results={msg.results} chart={msg.chart} />}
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
  // Stable per-mount conversation id so the backend can remember context
  // for follow-up questions ("delete those", "only the 2024 ones").
  const sessionIdRef = useRef<string>(
    (globalThis.crypto?.randomUUID?.() ?? `sess-${Date.now()}-${Math.random().toString(36).slice(2)}`),
  );
  const [input, setInput] = useState('');

  // F2 — query history panel
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  const {
    selectedConnectionIds, chatMessages, addChatMessage,
    updateLastMessage, chatLoading, setChatLoading, clearChat,
  } = useDatabaseStore();

  const loadHistory = useCallback(async () => {
    const cid = useDatabaseStore.getState().selectedConnectionIds[0];
    if (!cid) { setHistoryItems([]); return; }
    setHistoryLoading(true);
    try {
      const res = await databaseApi.getHistory(cid, 50);
      setHistoryItems(res.history);
    } catch {
      setHistoryItems([]);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const toggleHistory = useCallback(() => {
    setHistoryOpen((open) => {
      const next = !open;
      if (next) loadHistory();
      return next;
    });
  }, [loadHistory]);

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
          case 'intent':
            updateLastMessage({ intent: event.data as IntentData });
            break;
          case 'sql': updateLastMessage({ sql: event.data as string }); break;
          case 'results': updateLastMessage({ results: event.data as ChatMessage['results'] }); break;
          case 'chart': updateLastMessage({ chart: event.data as ChartSpec }); break;
          case 'locate': updateLastMessage({ locate: event.data as LocateData }); break;
          case 'safety_analysis':
            updateLastMessage({ safety_analysis: event.data as SafetyAnalysisData });
            break;
          case 'confirmation_required': {
            const cd = event.data as {
              confirmation_id: string;
              sql: string;
              operation: string;
              risk_level: string;
              summary: string;
              requires_typed_confirmation: boolean;
            };
            updateLastMessage({
              confirmation_id: cd.confirmation_id,
              confirmation_status: 'pending',
              requires_typed_confirmation: cd.requires_typed_confirmation,
              loading: false,
            });
            break;
          }
          case 'clarification_needed':
            updateLastMessage({
              content: event.data as string,
              loading: false,
              error: undefined,
            });
            break;
          case 'text': updateLastMessage({ content: event.data as string, loading: false }); break;
          case 'error': updateLastMessage({ error: event.data as string, loading: false }); break;
          case 'done': {
            updateLastMessage({ loading: false });
            // Auto-refresh schemas after a write so sidebar counts update immediately
            const doneData = event.data as { intent?: string; operation?: string };
            const op = doneData?.operation?.toUpperCase() ?? '';
            const isWriteOp = ['INSERT', 'UPDATE', 'DELETE', 'DROP', 'CREATE', 'ALTER', 'TRUNCATE', 'DML', 'DDL'].includes(op);
            if (isWriteOp) {
              const connIds = useDatabaseStore.getState().selectedConnectionIds;
              connIds.forEach((cid) => {
                databaseApi.getSchema(cid)
                  .then((s) => useDatabaseStore.getState().setSchema(cid, s))
                  .catch(() => {});
              });
            }
            break;
          }
        }
      }, sessionIdRef.current);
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

        {selectedConnectionIds.length > 0 && (
          <Tooltip title="Query history" arrow>
            <IconButton size="small" onClick={toggleHistory} aria-label="Query history"
              sx={{ p: 0.4, color: historyOpen ? 'primary.main' : 'text.disabled', '&:hover': { color: 'text.secondary' } }}>
              <HistoryIcon size={14} />
            </IconButton>
          </Tooltip>
        )}

        {chatMessages.length > 0 && (
          <Tooltip title="Clear conversation" arrow>
            <IconButton size="small" onClick={clearChat} aria-label="Clear chat" sx={{ p: 0.4, color: 'text.disabled', '&:hover': { color: 'text.secondary' } }}>
              <Trash2 size={13} />
            </IconButton>
          </Tooltip>
        )}
      </Box>

      {/* ── History panel (F2) ── */}
      <Collapse in={historyOpen} sx={{ flexShrink: 0 }}>
        <Box sx={{
          maxHeight: 220, overflowY: 'auto',
          borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'}`,
          bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.015)',
        }}>
          <Box sx={{ px: 1.5, py: 0.75, display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <HistoryIcon size={12} style={{ color: theme.palette.text.secondary }} />
            <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600, color: 'text.secondary', flex: 1 }}>
              Recent queries
            </Typography>
            <Tooltip title="Refresh" arrow>
              <IconButton size="small" onClick={loadHistory} aria-label="Refresh history" sx={{ p: 0.3, color: 'text.disabled' }}>
                <RotateCcw size={11} />
              </IconButton>
            </Tooltip>
          </Box>
          {historyLoading ? (
            <Box sx={{ px: 1.5, py: 1, display: 'flex', justifyContent: 'center' }}>
              <CircularProgress size={14} />
            </Box>
          ) : historyItems.length === 0 ? (
            <Typography variant="caption" sx={{ display: 'block', px: 1.5, pb: 1, fontSize: 11, color: 'text.disabled' }}>
              No past queries yet.
            </Typography>
          ) : (
            historyItems.map((h) => {
              const cid = h.connection_id || selectedConnectionIds[0];
              return (
                <Box
                  key={h.id}
                  sx={{
                    px: 1.5, py: 0.6, display: 'flex', alignItems: 'center', gap: 0.75,
                    borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)'}`,
                    '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.06) },
                  }}
                >
                  <Box
                    role="button"
                    tabIndex={0}
                    onClick={() => { setInput(h.question); setHistoryOpen(false); textRef.current?.focus(); }}
                    onKeyDown={(e) => { if (e.key === 'Enter') { setInput(h.question); setHistoryOpen(false); } }}
                    sx={{ flex: 1, minWidth: 0, cursor: 'pointer', display: 'flex', flexDirection: 'column', gap: 0.15, outline: 'none' }}
                  >
                    <Typography variant="caption" sx={{ fontSize: 11.5, color: 'text.primary', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {h.question}
                    </Typography>
                    <Typography variant="caption" sx={{ fontSize: 9.5, color: 'text.disabled' }}>
                      {(h.operation || h.intent || '—')} · {h.rows_returned ?? 0} rows
                    </Typography>
                  </Box>
                  {!!h.rows_returned && !!cid && (
                    <Box sx={{ display: 'flex', gap: 0.3, flexShrink: 0 }}>
                      {(['csv', 'xlsx'] as const).map((fmt) => (
                        <Tooltip key={fmt} title={`Download ${fmt.toUpperCase()}`} arrow>
                          <Box
                            role="button"
                            tabIndex={0}
                            onClick={() => triggerDownload(databaseApi.exportUrl(h.id, cid, fmt))}
                            onKeyDown={(e) => { if (e.key === 'Enter') triggerDownload(databaseApi.exportUrl(h.id, cid, fmt)); }}
                            sx={{
                              px: 0.6, height: 18, display: 'flex', alignItems: 'center',
                              borderRadius: '4px', cursor: 'pointer', userSelect: 'none', outline: 'none',
                              fontSize: 9, fontWeight: 700, letterSpacing: 0.3, color: 'text.disabled',
                              border: `1px solid ${isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)'}`,
                              '&:hover': { color: 'primary.main', borderColor: alpha(theme.palette.primary.main, 0.4) },
                            }}
                          >
                            {fmt.toUpperCase()}
                          </Box>
                        </Tooltip>
                      ))}
                    </Box>
                  )}
                </Box>
              );
            })
          )}
        </Box>
      </Collapse>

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
