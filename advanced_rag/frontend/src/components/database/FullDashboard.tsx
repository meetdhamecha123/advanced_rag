/**
 * FullDashboard — a whole-database, multi-panel dashboard.
 *
 * Streams verified panels from POST /db/dashboard/stream (an LLM plans ~6 analytics, each
 * answered by the NL→SQL DB agent), rendering every panel through MiniDashboard so each is
 * the same trusted, chart-critic'd result as a normal db_query. A "Send to Slack" action
 * captures the rendered dashboard to a PDF client-side (pixel-perfect) and, after an
 * explicit confirm + channel pick, uploads it via /integrations/slack/send-pdf.
 */
import { useCallback, useEffect, useMemo, useRef, useState, lazy, Suspense } from 'react';
import {
  Box, Paper, Typography, Button, CircularProgress, alpha,
  Dialog, DialogTitle, DialogContent, DialogActions, Menu, MenuItem, Select, TextField,
  FormControl, InputLabel, IconButton, Tooltip, ListItemText,
} from '@mui/material';
import { ThemeProvider, createTheme } from '@mui/material/styles';
import {
  PictureAsPdfRounded, SendRounded, CloseRounded, DownloadRounded, AutoAwesomeRounded,
  LightModeRounded, DarkModeRounded, StopRounded, PaletteRounded, KeyboardArrowDownRounded, DoneAllRounded,
  WallpaperRounded,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';
import { databaseApi } from '@/api/database';
import type { DashboardPanel } from '@/stores/useAgentStore';
import { dashboardToPdf } from './dashboardPdf';
import {
  colorsFor, DASH_PALETTE, DASH_THEMES, paletteFor, REPORT_THEMES, reportThemeFor,
  type Colors, type DashMode, type ReportTheme,
} from './dashboardTheme';
import { buildDashboard, fmtNum, isMoney, narrate, type DashTile } from './dashboardSpec';

const MiniDashboard = lazy(() => import('./MiniDashboard'));

// ── Editorial "annual report" typography (the PDF's printed-report look) ────────────
// The paper / ink / rule COLOURS come from the chosen ReportTheme (Ivory / Midnight Navy /
// …) and are passed in per-render; only the serif/sans font stacks are fixed here.
const SERIF = "Georgia, 'Times New Roman', 'Noto Serif', serif";
const SANS = "'Segoe UI', system-ui, -apple-system, sans-serif";

// ── Helpers to turn each verified panel into a compact BI grid tile ─────────────────
function pretty(c?: string): string {
  return (c || '').replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase()).trim();
}
function shorten(q: string, n = 52): string {
  const t = (q || '').replace(/\?+$/, '').trim();
  return t.length > n ? `${t.slice(0, n).trim()}…` : t;
}
// The best chart to show for a panel (verified hero, else first real chart).
function heroOf(p: Panel): DashTile | undefined {
  const tiles = buildDashboard(p.columns, p.rows, p.chart, p.title);
  return tiles.find((t) => t.type !== 'kpi');
}
// A concise tile title from the hero (e.g. "Total Revenue by Month"), else the question.
function tileTitle(hero: DashTile | undefined, fallback: string): string {
  if (!hero) return shorten(fallback);
  const y = hero.y?.[0]; const x = hero.x;
  if (y && x) return `${pretty(y)} by ${pretty(x)}`;
  if (x) return pretty(x);
  return shorten(fallback);
}
// Grid span (of 12): trends / stacks / heatmaps read wide; the rest pack compactly.
function spanFor(hero: DashTile | undefined): number {
  const t = hero?.type;
  if (t === 'line' || t === 'area' || t === 'stackedBar' || t === 'combo' || t === 'heatmap' || t === 'bar3d') return 8;
  return 4;
}
interface BandKpi { label: string; value: number; money: boolean; accent: string }
// A global KPI band synthesised from the panels — one headline TOTAL per sum-based panel
// (revenue, orders, purchases…). Averages/rates are skipped (summing them is meaningless).
function bandKpis(panels: Panel[], palette: string[] = DASH_PALETTE): BandKpi[] {
  const out: BandKpi[] = [];
  const seen = new Set<string>();
  for (const p of panels) {
    const tiles = buildDashboard(p.columns, p.rows, p.chart, p.title);
    const kpiTile = tiles.find((t) => t.type === 'kpi');
    const sum = kpiTile?.kpis?.find((k) => k.kind === 'sum');
    if (!sum || typeof sum.value !== 'number') continue;
    const label = String(sum.label);
    if (/avg|average|mean|rate|score|rating|percent|ratio|per\s/i.test(label)) continue;
    const key = label.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      label: pretty(label.replace(/^total\s+/i, 'Total ')),
      value: sum.value, money: isMoney(label),
      accent: palette[out.length % palette.length],
    });
    if (out.length >= 5) break;
  }
  return out;
}

// The PDF is captured from an OFF-SCREEN copy rendered in this LIGHT theme, so the export
// looks like a clean printed report (light charts, white cards) instead of a dark screenshot.
const printTheme = createTheme({
  palette: {
    mode: 'light',
    background: { paper: '#ffffff', default: '#ffffff' },
    primary: { main: '#4f46e5' },
    text: { primary: '#111827', secondary: '#4b5563' },
    divider: '#e5e7eb',
  },
});

// The panel shape lives in the agent store (it's persisted into chat history so reopening a
// dashboard replays the saved panels instead of re-streaming them through the LLM).
type Panel = DashboardPanel;

// Strip markdown (**, *, `, #, list dashes) so the answer reads as clean prose in the PDF
// instead of showing literal "**bold**" syntax. Also collapse the long "2012-07: 69 - …"
// data dumps to a short narrative — the data table below already lists every value.
function Sw({ cols, n = 5, border }: { cols: string[]; n?: number; border: string }) {
  return (
    <Box sx={{ display: 'inline-flex', borderRadius: '5px', overflow: 'hidden', boxShadow: `inset 0 0 0 1px ${border}` }}>
      {cols.slice(0, n).map((c, i) => <Box key={i} sx={{ width: 11, height: 14, bgcolor: c }} />)}
    </Box>
  );
}

// Compact palette picker for the report header — swatch button → menu of curated themes.
function ThemeMenu({ themeId, onChange, C }: {
  themeId: string; onChange: (id: string) => void; C: Colors;
}) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null);
  const cur = DASH_THEMES.find((t) => t.id === themeId) || DASH_THEMES[0];
  return (
    <>
      <Tooltip title="Colour theme" arrow>
        <Box role="button" tabIndex={0} onClick={(e) => setAnchor(e.currentTarget)}
          sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'pointer',
            px: 0.6, py: 0.35, borderRadius: 2, bgcolor: alpha(C.ink, 0.05), border: `1px solid ${C.border}`,
            '&:hover': { borderColor: alpha(cur.palette[0], 0.6) } }}>
          <PaletteRounded sx={{ fontSize: 14, color: C.muted }} />
          <Sw cols={cur.palette} n={4} border={C.border} />
          <KeyboardArrowDownRounded sx={{ fontSize: 14, color: C.muted }} />
        </Box>
      </Tooltip>
      <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ paper: { sx: { mt: 0.5, minWidth: 172, borderRadius: 2, bgcolor: C.card, color: C.ink, border: `1px solid ${C.border}` } } }}>
        {DASH_THEMES.map((t) => {
          const on = t.id === themeId;
          return (
            <MenuItem key={t.id} dense onClick={() => { onChange(t.id); setAnchor(null); }} sx={{ py: 0.55, gap: 1 }}>
              <Sw cols={t.palette} n={5} border={C.border} />
              <ListItemText primary={t.name} primaryTypographyProps={{ sx: { fontSize: 12, fontWeight: on ? 700 : 500, color: C.ink } }} />
              {on && <DoneAllRounded sx={{ fontSize: 14, color: t.palette[0] }} />}
            </MenuItem>
          );
        })}
      </Menu>
    </>
  );
}

// A tiny "paper" preview chip: the report background with a heading bar, a rule + a sub-text mark.
function PaperSwatch({ rt, w = 26, h = 18 }: { rt: ReportTheme; w?: number; h?: number }) {
  return (
    <Box sx={{ width: w, height: h, borderRadius: '4px', bgcolor: rt.paper, position: 'relative',
      overflow: 'hidden', boxShadow: `inset 0 0 0 1px ${rt.hair}`, flexShrink: 0 }}>
      <Box sx={{ position: 'absolute', top: 4, left: 4, width: w - 12, height: 2, bgcolor: rt.ink, borderRadius: '1px' }} />
      <Box sx={{ position: 'absolute', top: 9, left: 4, right: 4, height: '1px', bgcolor: rt.hair }} />
      <Box sx={{ position: 'absolute', bottom: 3, left: 4, width: 8, height: 3, bgcolor: rt.sub, borderRadius: '1px' }} />
    </Box>
  );
}

// Report BACKGROUND picker — swatch button → menu of paper themes (Ivory / Midnight Navy / …).
// Separate from the chart-colour ThemeMenu: this styles the exported report's paper + chrome.
function ReportThemeMenu({ themeId, onChange, C }: {
  themeId: string; onChange: (id: string) => void; C: Colors;
}) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null);
  const cur = reportThemeFor(themeId);
  return (
    <>
      <Tooltip title="Report background (PDF)" arrow>
        <Box role="button" tabIndex={0} onClick={(e) => setAnchor(e.currentTarget)}
          sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'pointer',
            px: 0.6, py: 0.35, borderRadius: 2, bgcolor: alpha(C.ink, 0.05), border: `1px solid ${C.border}`,
            '&:hover': { borderColor: alpha(C.ink, 0.3) } }}>
          <WallpaperRounded sx={{ fontSize: 14, color: C.muted }} />
          <PaperSwatch rt={cur} />
          <KeyboardArrowDownRounded sx={{ fontSize: 14, color: C.muted }} />
        </Box>
      </Tooltip>
      <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ paper: { sx: { mt: 0.5, minWidth: 194, maxHeight: 400, borderRadius: 2, bgcolor: C.card, color: C.ink, border: `1px solid ${C.border}` } } }}>
        <Typography sx={{ px: 1.5, py: 0.5, fontSize: 10, fontWeight: 700, letterSpacing: '.06em', textTransform: 'uppercase', color: C.muted }}>
          Report paper
        </Typography>
        {REPORT_THEMES.map((t) => {
          const on = t.id === themeId;
          return (
            <MenuItem key={t.id} dense onClick={() => { onChange(t.id); setAnchor(null); }} sx={{ py: 0.55, gap: 1 }}>
              <PaperSwatch rt={t} />
              <ListItemText primary={t.name} primaryTypographyProps={{ sx: { fontSize: 12, fontWeight: on ? 700 : 500, color: C.ink } }} />
              {on && <DoneAllRounded sx={{ fontSize: 14, color: C.ink }} />}
            </MenuItem>
          );
        })}
      </Menu>
    </>
  );
}

function cleanSummary(s: string, max = 240): string {
  const text = (s || '')
    .replace(/\*\*/g, '').replace(/`/g, '').replace(/^#+\s*/gm, '').replace(/\*/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  // Prefer the leading narrative before the per-row listing (before the first "date: value").
  const cut = text.search(/\b\d{4}[-/]\d{1,2}\b\s*[:-]/);
  const head = cut > 40 ? text.slice(0, cut).trim().replace(/[-–:]\s*$/, '') : text;
  return head.length > max ? `${head.slice(0, max).trim()}…` : head;
}

// Compact data table under each chart — gives the PDF the raw numbers, not just visuals.
// Capped (6 rows × 6 cols) so panels stay readable and html2canvas captures them cleanly.
// Format a table cell: measures (money / large / decimal numbers) become compact "$3.8B"
// / "200.9k"; dimensions (years, short ids, dates, text) stay raw. Fixes the ugly raw
// "3753011441.9800014" in the exported report.
function fmtCell(col: string, v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  const s = String(v).trim();
  const n = Number(s.replace(/,/g, ''));
  const isNum = s !== '' && !Number.isNaN(n) && !/[a-df-zA-DF-Z:]/.test(s); // allow exponent 'e', block dates/text
  if (isNum && (isMoney(col) || Math.abs(n) >= 10000 || s.includes('.'))) {
    return (isMoney(col) ? '$' : '') + fmtNum(n);
  }
  return s;
}
function colIsNumeric(rows: unknown[][], ci: number): boolean {
  let seen = 0;
  for (const r of rows.slice(0, 20)) {
    const v = r[ci];
    if (v === null || v === undefined || v === '') continue;
    seen++;
    const s = String(v).trim();
    if (Number.isNaN(Number(s.replace(/,/g, ''))) || /[a-df-zA-DF-Z:]/.test(s)) return false;
  }
  return seen > 0;
}

function PanelTable({ columns, rows, rt, accent = '#2F5D8A', maxCols = 6, maxRows = 8 }: {
  columns: string[]; rows: unknown[][]; rt: ReportTheme; accent?: string; maxCols?: number; maxRows?: number;
}) {
  const cols = columns.slice(0, maxCols);
  const preview = rows.slice(0, maxRows);
  if (!cols.length || !preview.length) return null;
  const numeric = cols.map((_, ci) => colIsNumeric(rows, ci));
  const cell = {
    p: '4px 9px', whiteSpace: 'nowrap', maxWidth: 200,
    overflow: 'hidden', textOverflow: 'ellipsis', fontSize: 11, color: rt.ink,
  } as const;
  return (
    <Box sx={{ mt: 1, overflowX: 'auto' }}>
      <Box component="table" sx={{ width: '100%', borderCollapse: 'collapse', fontFamily: SANS,
        border: `1px solid ${rt.hair}` }}>
        <Box component="thead">
          <Box component="tr">
            {cols.map((c, ci) => (
              <Box component="th" key={c} sx={{ ...cell, bgcolor: accent, color: '#fff', fontFamily: SANS,
                textAlign: numeric[ci] ? 'right' : 'left', fontWeight: 700, fontSize: 10,
                textTransform: 'uppercase', letterSpacing: '.03em' }}>{pretty(c)}</Box>
            ))}
          </Box>
        </Box>
        <Box component="tbody">
          {preview.map((r, ri) => (
            <Box component="tr" key={ri} sx={{ bgcolor: ri % 2 ? alpha(accent, rt.dark ? 0.14 : 0.055) : 'transparent' }}>
              {cols.map((c, ci) => (
                <Box component="td" key={ci}
                  sx={{ ...cell, borderTop: `1px solid ${rt.hair}`, textAlign: numeric[ci] ? 'right' : 'left',
                    fontVariantNumeric: numeric[ci] ? 'tabular-nums' : 'normal',
                    fontWeight: numeric[ci] ? 600 : 400 }}
                  title={r[ci] == null ? '' : String(r[ci])}>
                  {fmtCell(c, r[ci])}
                </Box>
              ))}
            </Box>
          ))}
        </Box>
      </Box>
      {rows.length > preview.length && (
        <Typography sx={{ display: 'block', mt: 0.5, fontFamily: SANS, fontSize: 10, fontStyle: 'italic', color: rt.sub }}>
          +{rows.length - preview.length} more rows
        </Typography>
      )}
    </Box>
  );
}

// Editorial section header: a small serial number + a serif ALL-CAPS title, underlined by a
// near-black rule with a thin accent stripe beneath (the signature printed-report look).
function SectionHead({ n, title, accent, ink, verified }: {
  n?: number; title: string; accent: string; ink: string; verified?: boolean;
}) {
  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
        {n != null && (
          <Typography component="span" sx={{ fontFamily: SERIF, fontWeight: 700, fontSize: 13,
            color: accent, letterSpacing: '.04em' }}>{String(n).padStart(2, '0')}</Typography>
        )}
        <Typography noWrap sx={{ flex: 1, minWidth: 0, fontFamily: SERIF, fontWeight: 700, fontSize: 17,
          color: ink, textTransform: 'uppercase', letterSpacing: '.02em', lineHeight: 1.15 }}>{title}</Typography>
        {verified && (
          <Typography component="span" sx={{ fontFamily: SANS, fontSize: 9, fontWeight: 700,
            letterSpacing: '.06em', color: '#4FA96B', textTransform: 'uppercase', whiteSpace: 'nowrap' }}>✓ Verified</Typography>
        )}
      </Box>
      <Box sx={{ mt: 0.5, height: 2, bgcolor: ink }} />
      <Box sx={{ mt: '2px', height: 1, width: 68, bgcolor: accent }} />
    </Box>
  );
}

export default function FullDashboard({ connectionId, connectionName, goal, autoSlack, initialPanels, onPanelsReady }: {
  connectionId: string; connectionName?: string; goal: string; autoSlack?: boolean;
  // Replay mode: panels saved in chat history. When present the dashboard renders them
  // directly and NEVER streams/regenerates (no LLM tokens). onPanelsReady fires once after a
  // FRESH build so the parent can persist the panels into history for next time.
  initialPanels?: Panel[];
  onPanelsReady?: (panels: Panel[]) => void;
}) {
  // True only when opened from history with saved panels → skip the whole build pipeline.
  // Captured once at mount (via useRef) so it never flips when we later save our own panels.
  const replay = useRef((initialPanels?.length ?? 0) > 0).current;
  // The dashboard renders on its own LIGHT-by-default report canvas (colourful even when the
  // app is dark); the ☀/☾ toggle flips just this panel.
  const [dashMode, setDashMode] = useState<DashMode>('light');
  const dark = dashMode === 'dark';
  const C = colorsFor(dark);
  // Colour theme shared across every panel + the KPI band (persisted, same key as MiniDashboard).
  const [themeId, setThemeId] = useState<string>(
    () => (typeof localStorage !== 'undefined' && localStorage.getItem('dash-theme')) || 'vivid');
  const PAL = paletteFor(themeId);
  const pickTheme = (id: string) => { setThemeId(id); try { localStorage.setItem('dash-theme', id); } catch { /* ignore */ } };
  // Report BACKGROUND theme — the exported PDF's paper/ink/rules (persisted separately).
  const [reportThemeId, setReportThemeId] = useState<string>(
    () => (typeof localStorage !== 'undefined' && localStorage.getItem('dash-report-theme')) || 'ivory');
  const RT = reportThemeFor(reportThemeId);
  const pickReportTheme = (id: string) => { setReportThemeId(id); try { localStorage.setItem('dash-report-theme', id); } catch { /* ignore */ } };
  const { enqueueSnackbar } = useSnackbar();

  const [panels, setPanels] = useState<Panel[]>(() => initialPanels ?? []);
  const [plan, setPlan] = useState<string[]>([]);
  const [status, setStatus] = useState<'planning' | 'running' | 'done' | 'error'>(replay ? 'done' : 'planning');
  const [error, setError] = useState('');
  const rootRef = useRef<HTMLDivElement>(null);
  const printRef = useRef<HTMLDivElement>(null);
  const [capturing, setCapturing] = useState(false); // mounts the off-screen light copy
  const started = useRef(false);

  // Slack send modal
  const [slackOpen, setSlackOpen] = useState(false);
  const [channels, setChannels] = useState<{ id: string; name: string }[]>([]);
  const [channel, setChannel] = useState('');
  const [message, setMessage] = useState('');
  const [chLoading, setChLoading] = useState(false);
  const [busy, setBusy] = useState(false); // capturing PDF for download
  const abortRef = useRef<AbortController | null>(null);

  const stopBuilding = useCallback(() => {
    abortRef.current?.abort();
    setStatus((s) => (s === 'planning' || s === 'running' ? 'done' : s));
  }, []);

  // ── Stream the dashboard once on mount (abortable via the Stop button) ───────
  // Skipped entirely in replay mode — reopening a saved dashboard must NOT re-run the LLM.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (replay) return;   // history → render saved panels, no plan/query, no tokens burned
    const controller = new AbortController();
    abortRef.current = controller;
    databaseApi.streamDashboard(connectionId, goal, (ev) => {
      if (ev.type === 'plan') { setPlan((ev.questions as string[]) || []); setStatus('running'); }
      else if (ev.type === 'panel') setPanels((p) => [...p, ev.panel as Panel]);
      else if (ev.type === 'done') setStatus('done');
      else if (ev.type === 'error') setError(String(ev.error || ''));
    }, controller.signal)
      .then(() => setStatus((s) => (s === 'error' ? s : 'done')))
      .catch((e) => {
        if (e instanceof DOMException && e.name === 'AbortError') { setStatus('done'); return; }
        setError(e instanceof Error ? e.message : String(e)); setStatus('error');
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // After a FRESH build finishes, hand the panels up ONCE so the parent saves them into chat
  // history (→ next open replays them, no regeneration). Never fires in replay mode.
  const reportedRef = useRef(false);
  useEffect(() => {
    if (replay || reportedRef.current) return;
    if (status === 'done' && panels.length > 0) {
      reportedRef.current = true;
      onPanelsReady?.(panels);
    }
  }, [replay, status, panels, onPanelsReady]);

  const title = `${connectionName || 'Database'} — Dashboard`;
  const fileBase = (connectionName || 'dashboard').replace(/\W+/g, '_');

  // Render the off-screen LIGHT copy, wait for it to mount + its charts to paint, then
  // capture THAT (never the dark on-screen version — that's what made the PDF look dark).
  const capturePdf = useCallback(async (): Promise<Blob> => {
    setCapturing(true);
    try {
      // 1) Wait until the off-screen light copy is actually in the DOM.
      for (let i = 0; i < 60 && !printRef.current; i++) {
        await new Promise((r) => requestAnimationFrame(r));
      }
      // 2) Let ALL off-screen ECharts canvases finish drawing.
      // Charts render instantly in the print copy (animate=false), but give many panels a
      // beat to paint before html2canvas snapshots them.
      await new Promise((r) => setTimeout(r, 1300));
      const target = printRef.current;
      if (!target) throw new Error('Could not render the report for export — please retry.');
      return await dashboardToPdf(target, title, RT);
    } finally {
      setCapturing(false);
    }
  }, [title, RT]);

  const downloadPdf = useCallback(async () => {
    setBusy(true);
    try {
      const blob = await capturePdf();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `${fileBase}.pdf`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      enqueueSnackbar(e instanceof Error ? e.message : 'PDF export failed', { variant: 'error' });
    } finally { setBusy(false); }
  }, [capturePdf, fileBase, enqueueSnackbar]);

  const openSlack = useCallback(async () => {
    setSlackOpen(true);
    setChLoading(true);
    try {
      const r = await databaseApi.listSlackChannels();
      setChannels(r.channels);
      // If the user named a channel in their request (e.g. "send to #social"), preselect it.
      const wanted = (goal.match(/#([a-z0-9_-]+)/i)?.[1] || '').toLowerCase();
      const match = wanted ? r.channels.find((c) => c.name.toLowerCase() === wanted) : undefined;
      if (match || r.channels[0]) setChannel((match || r.channels[0]).id);
      setMessage(`${title} (${panels.length} charts)`);
    } catch (e) {
      enqueueSnackbar(e instanceof Error ? e.message : 'Could not load Slack channels — is Slack connected?', { variant: 'error' });
    } finally { setChLoading(false); }
  }, [title, panels.length, goal, enqueueSnackbar]);

  // If the user's request said "send to Slack", open the send modal automatically once the
  // dashboard has finished building (charts must be rendered before we can capture the PDF).
  const autoSlackFired = useRef(false);
  useEffect(() => {
    // Never re-open the send modal when replaying a saved dashboard from history.
    if (!replay && autoSlack && !autoSlackFired.current && status === 'done' && panels.length > 0) {
      autoSlackFired.current = true;
      void openSlack();
    }
  }, [replay, autoSlack, status, panels.length, openSlack]);

  // If the user's request asked to email the dashboard, capture the EXACT browser-rendered PDF
  // (with all KPI cards, live ECharts graphs, and theme colors) and send it via Gmail attachment.
  const autoEmailFired = useRef(false);
  useEffect(() => {
    if (!replay && !autoEmailFired.current && status === 'done' && panels.length > 0) {
      const emailMatch = goal.match(/([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})/i);
      const isEmailGoal = goal.toLowerCase().includes('email') || goal.toLowerCase().includes('mail') || goal.toLowerCase().includes('send');
      if (emailMatch && isEmailGoal) {
        autoEmailFired.current = true;
        const targetEmail = emailMatch[1];
        enqueueSnackbar(`Building dashboard PDF and sending to ${targetEmail}…`, { variant: 'info', autoHideDuration: 4000 });
        void (async () => {
          try {
            const blob = await capturePdf();
            await databaseApi.sendPdfToGmail(blob, targetEmail, title, `Please find attached the dashboard PDF report: ${title}`, `${fileBase}.pdf`);
            enqueueSnackbar(`Dashboard PDF emailed to ${targetEmail} ✓`, { variant: 'success' });
          } catch (e) {
            enqueueSnackbar(e instanceof Error ? e.message : 'Email send failed', { variant: 'error' });
          }
        })();
      }
    }
  }, [replay, goal, status, panels.length, capturePdf, title, fileBase, enqueueSnackbar]);

  // Close the modal IMMEDIATELY and run the (slow) PDF capture + Slack upload in the
  // background, toasting progress → success/failure. The user is never blocked on a spinner.
  const confirmSend = useCallback(() => {
    if (!channel) return;
    const ch = channel;
    const msg = message || title;
    setSlackOpen(false);
    enqueueSnackbar('Building dashboard PDF and sending to Slack…', { variant: 'info', autoHideDuration: 4000 });
    void (async () => {
      try {
        const blob = await capturePdf();
        await databaseApi.sendPdfToSlack(blob, ch, msg, `${fileBase}.pdf`);
        enqueueSnackbar('Dashboard PDF sent to Slack ✓', { variant: 'success' });
      } catch (e) {
        enqueueSnackbar(e instanceof Error ? e.message : 'Slack send failed', { variant: 'error' });
      }
    })();
  }, [capturePdf, channel, message, title, fileBase, enqueueSnackbar]);

  const running = status === 'planning' || status === 'running';
  const canExport = panels.length > 0;
  // Headline KPI band, recomputed only when the panel set changes.
  const band = useMemo(() => bandKpis(panels, PAL), [panels, PAL]);

  return (
    <Box sx={{ bgcolor: C.page, border: `1px solid ${C.border}`, borderRadius: 3, p: { xs: 1.25, sm: 1.75 },
               width: '100%', minWidth: 0, overflow: 'hidden' }}>
      {/* ── Header + actions ─────────────────────────────────────────────── */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
        <AutoAwesomeRounded sx={{ fontSize: 18, color: PAL[0] }} />
        <Typography sx={{ fontWeight: 800, fontSize: 15, color: C.ink }}>{title}</Typography>
        {running && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, ml: 0.5 }}>
            <CircularProgress size={13} />
            <Typography variant="caption" sx={{ color: C.sub }}>
              {status === 'planning' ? 'Planning analytics…' : `Building charts… ${panels.length}${plan.length ? `/${plan.length}` : ''}`}
            </Typography>
          </Box>
        )}
        <Box sx={{ flex: 1 }} />
        {/* Report background picker — the exported PDF's paper (Ivory / Midnight Navy / …) */}
        <ReportThemeMenu themeId={reportThemeId} onChange={pickReportTheme} C={C} />
        {/* Colour theme picker — recolours every panel + the KPI band */}
        <ThemeMenu themeId={themeId} onChange={pickTheme} C={C} />
        {/* Light / dark toggle for the whole report */}
        <Box sx={{ display: 'inline-flex', p: 0.3, borderRadius: 2, bgcolor: alpha(C.ink, 0.05), border: `1px solid ${C.border}` }}>
          {(['light', 'dark'] as const).map((m) => {
            const active = dashMode === m;
            const Icon = m === 'light' ? LightModeRounded : DarkModeRounded;
            return (
              <Tooltip key={m} title={`${m === 'light' ? 'Light' : 'Dark'} report`} arrow>
                <Box role="button" tabIndex={0} aria-pressed={active} onClick={() => setDashMode(m)}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setDashMode(m); } }}
                  sx={{ width: 26, height: 22, borderRadius: 1.5, cursor: 'pointer', display: 'flex', alignItems: 'center',
                    justifyContent: 'center', bgcolor: active ? C.card : 'transparent',
                    boxShadow: active ? '0 1px 2px rgba(0,0,0,0.15)' : 'none', color: active ? C.ink : C.muted, transition: 'all .15s' }}>
                  <Icon sx={{ fontSize: 13 }} />
                </Box>
              </Tooltip>
            );
          })}
        </Box>
        {running ? (
          <Button size="small" variant="outlined" color="error" startIcon={<StopRounded sx={{ fontSize: 16 }} />}
            onClick={stopBuilding} sx={{ textTransform: 'none' }}>
            Stop
          </Button>
        ) : (
          <Button size="small" variant="outlined" startIcon={busy ? <CircularProgress size={13} /> : <DownloadRounded />}
            disabled={!canExport || busy} onClick={downloadPdf}
            sx={{ textTransform: 'none', color: C.ink, borderColor: C.border,
                  '&:hover': { borderColor: PAL[0], bgcolor: alpha(PAL[0], 0.06) } }}>
            Export PDF
          </Button>
        )}
      </Box>

      {status === 'error' && !panels.length && (
        <Typography color="warning.main" variant="body2" sx={{ my: 1 }}>{error || 'Could not build the dashboard.'}</Typography>
      )}

      {/* ── Live BI dashboard: a KPI band + a packed grid of compact chart tiles ──
          The layout is DYNAMIC — headline KPIs and tile spans are derived from whatever
          the database actually returned, not a fixed template. */}
      <Box ref={rootRef} sx={{ minWidth: 0, width: '100%' }}>
        {/* KPI band — headline totals synthesised across panels */}
        {band.length > 0 && (
          <Box sx={{ display: 'grid', gap: 1, mb: 1.5,
            gridTemplateColumns: { xs: 'repeat(2, 1fr)', sm: `repeat(${Math.min(band.length, 5)}, 1fr)` } }}>
            {band.map((k, i) => (
              <Box key={i} sx={{ position: 'relative', p: 1.4, borderRadius: 2.5, bgcolor: C.card,
                border: `1px solid ${C.border}`, overflow: 'hidden',
                boxShadow: dark ? 'none' : '0 1px 3px rgba(16,24,40,0.06)',
                '&::before': { content: '""', position: 'absolute', left: 0, top: 0, bottom: 0, width: 3,
                  background: `linear-gradient(180deg, ${k.accent}, ${alpha(k.accent, 0.5)})` } }}>
                <Typography noWrap title={k.label} sx={{ fontSize: 11, fontWeight: 600, color: C.sub }}>{k.label}</Typography>
                <Typography noWrap sx={{ fontSize: 22, fontWeight: 800, color: C.ink, lineHeight: 1.2 }}>
                  {(k.money ? '$' : '') + fmtNum(k.value)}
                </Typography>
              </Box>
            ))}
          </Box>
        )}

        {/* Compact chart grid — one small tile per panel, span adapts to the chart type */}
        <Box sx={{ display: 'grid', gap: 1.25, gridTemplateColumns: { xs: '1fr', md: 'repeat(12, 1fr)' } }}>
          {panels.map((p, i) => {
            const hero = heroOf(p);
            const span = spanFor(hero);
            const accent = PAL[i % PAL.length];
            // Deterministic executive one-liner (trend / leader), falling back to the answer.
            const insight = (hero && narrate(p.columns, p.rows, hero)) || cleanSummary(p.answer || '', 90);
            return (
              <Paper key={i} data-pdf-section elevation={0}
                sx={{ gridColumn: { xs: '1 / -1', md: `span ${span}` }, p: 1.5, borderRadius: 2.5,
                  border: `1px solid ${C.border}`, minWidth: 0, overflow: 'hidden', bgcolor: C.card,
                  boxShadow: dark ? 'none' : '0 1px 3px rgba(16,24,40,0.06)',
                  transition: 'box-shadow .2s, transform .2s, border-color .2s',
                  '&:hover': { boxShadow: dark ? '0 6px 24px rgba(0,0,0,0.35)' : '0 8px 26px rgba(16,24,40,0.12)',
                    borderColor: alpha(accent, 0.5), transform: 'translateY(-2px)' } }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.5 }}>
                  <Box sx={{ width: 7, height: 7, borderRadius: '2px', flexShrink: 0, bgcolor: accent }} />
                  <Typography noWrap title={p.title} sx={{ fontWeight: 700, fontSize: 12.5, color: C.ink }}>
                    {tileTitle(hero, p.title)}
                  </Typography>
                  <Box component="span" sx={{ ml: 'auto', flexShrink: 0, fontSize: 9.5, fontWeight: 700,
                    color: '#10B981', bgcolor: alpha('#10B981', 0.12), borderRadius: 1, px: 0.6, py: 0.1 }}>✓ Verified</Box>
                </Box>
                {insight && (
                  <Typography title={insight}
                    sx={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical',
                      overflow: 'hidden', fontSize: 11, lineHeight: 1.4, color: C.sub, mb: 0.75 }}>
                    {insight}
                  </Typography>
                )}
                <Suspense fallback={<Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}><CircularProgress size={18} /></Box>}>
                  <MiniDashboard columns={p.columns} rows={p.rows} chart={p.chart} question={p.title}
                    height={span >= 8 ? 210 : 190} mode={dashMode} paletteId={themeId} toolbar={false} heroOnly />
                </Suspense>
              </Paper>
            );
          })}

          {/* Skeletons for planned-but-not-yet-finished panels */}
          {running && plan.slice(panels.length).map((q, i) => (
            <Paper key={`sk-${i}`} elevation={0}
              sx={{ gridColumn: { xs: '1 / -1', md: 'span 4' }, p: 1.5, borderRadius: 2.5,
                border: `1px solid ${C.border}`, opacity: 0.6, bgcolor: C.card, minHeight: 120 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                <CircularProgress size={12} />
                <Typography variant="caption" noWrap sx={{ color: C.sub }}>{shorten(q, 42)}</Typography>
              </Box>
            </Paper>
          ))}
        </Box>
      </Box>

      {/* Off-screen LIGHT copy — this is what the PDF captures, so the export is a clean,
          premium printed report (light charts on white) instead of a dark-UI screenshot.
          Mounted only while capturing. */}
      {capturing && (
        <Box sx={{ position: 'absolute', left: -12000, top: 0, width: 860, pointerEvents: 'none' }} aria-hidden>
          <ThemeProvider theme={printTheme}>
            <Box ref={printRef} sx={{ bgcolor: RT.paper, color: RT.ink, fontFamily: SERIF, p: '30px 34px 12px' }}>
              {/* ── Masthead cover — classic printed-report title block ─────────────── */}
              <Box data-pdf-cover sx={{ bgcolor: RT.paper, pb: 0.5 }}>
                <Box sx={{ height: 4, bgcolor: RT.ink, borderRadius: 0.5 }} />
                <Typography sx={{ mt: 1.5, fontFamily: SERIF, fontWeight: 800, fontSize: 40, lineHeight: 1.02,
                  letterSpacing: '-0.01em', color: RT.ink, textTransform: 'uppercase' }}>
                  Analytics Report
                </Typography>
                <Box sx={{ mt: 1.25, display: 'flex', alignItems: 'center', gap: 1.25, bgcolor: alpha(RT.ink, 0.06),
                  borderLeft: `4px solid ${PAL[0]}`, px: 1.75, py: 0.9 }}>
                  <Typography noWrap sx={{ fontFamily: SERIF, fontWeight: 700, fontSize: 17, letterSpacing: '.05em',
                    textTransform: 'uppercase', color: RT.ink }}>
                    {(connectionName || 'Database')} · Data Overview
                  </Typography>
                </Box>
                <Typography sx={{ mt: 1, fontFamily: SANS, fontSize: 11, color: RT.sub, letterSpacing: '.01em' }}>
                  {panels.length} verified chart{panels.length === 1 ? '' : 's'} · every panel critic-checked ·
                  generated {new Date().toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })}
                  {'  ·  Synapse Analytics'}
                </Typography>
              </Box>

              {/* ── Key figures strip — headline totals across ruled columns ────────── */}
              {band.length > 0 && (
                <Box data-pdf-section sx={{ bgcolor: RT.paper, mt: 2.5 }}>
                  <SectionHead title="Key Figures" accent={PAL[0]} ink={RT.ink} />
                  <Box sx={{ mt: 1.25, display: 'grid', gridTemplateColumns: `repeat(${Math.min(band.length, 5)}, 1fr)` }}>
                    {band.map((k, i) => (
                      <Box key={i} sx={{ px: 1.75, py: 0.5, borderLeft: i ? `1px solid ${RT.hair}` : 'none' }}>
                        <Typography noWrap sx={{ fontFamily: SANS, fontSize: 10, fontWeight: 600, textTransform: 'uppercase',
                          letterSpacing: '.06em', color: RT.sub, mb: 0.4 }}>{k.label}</Typography>
                        <Typography noWrap sx={{ fontFamily: SERIF, fontWeight: 800, fontSize: 25, color: RT.ink, lineHeight: 1.05 }}>
                          {(k.money ? '$' : '') + fmtNum(k.value)}
                        </Typography>
                      </Box>
                    ))}
                  </Box>
                </Box>
              )}

              {/* ── Numbered sections — one per verified panel ──────────────────────── */}
              {panels.map((p, i) => {
                const hero = heroOf(p);
                const accent = PAL[i % PAL.length];
                // The clean executive insight (trend / leader), NOT the raw "date: value" dump.
                const insight = (hero && narrate(p.columns, p.rows, hero)) || cleanSummary(p.answer || '', 150);
                // Trends/heatmaps read wide → chart on top, table below; the rest sit side-by-side.
                const wide = !!hero && ['line', 'area', 'heatmap', 'combo', 'stackedBar', 'bar3d'].includes(hero.type);
                const chart = (
                  <MiniDashboard columns={p.columns} rows={p.rows} chart={p.chart} question={p.title}
                    height={wide ? 232 : 210} mode={RT.dark ? 'dark' : 'light'} paletteId={themeId}
                    toolbar={false} animate={false} heroOnly />
                );
                return (
                  <Box key={i} data-pdf-section sx={{ bgcolor: RT.paper, mt: 2.5 }}>
                    <SectionHead n={i + 1} title={tileTitle(hero, p.title)} accent={accent} ink={RT.ink} verified />
                    {insight && (
                      <Typography sx={{ mt: 1, mb: 1.25, fontFamily: SANS, fontSize: 11.5, lineHeight: 1.55, color: RT.sub }}>
                        {insight}
                      </Typography>
                    )}
                    {wide ? (
                      <>
                        {chart}
                        <PanelTable columns={p.columns} rows={p.rows} rt={RT} accent={accent} maxCols={7} maxRows={8} />
                      </>
                    ) : (
                      <Box sx={{ display: 'grid', gridTemplateColumns: '1.32fr 1fr', gap: 2.5, alignItems: 'start' }}>
                        {chart}
                        <PanelTable columns={p.columns} rows={p.rows} rt={RT} accent={accent} maxCols={4} maxRows={9} />
                      </Box>
                    )}
                  </Box>
                );
              })}
            </Box>
          </ThemeProvider>
        </Box>
      )}

      {status === 'done' && !panels.length && (
        <Typography variant="body2" sx={{ my: 2, textAlign: 'center', color: C.sub }}>
          No chartable analytics could be generated for this database.
        </Typography>
      )}

      {/* ── Slack confirm modal (mandatory confirmation before sending) ───── */}
      <Dialog open={slackOpen} onClose={() => setSlackOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1.25 }}>
          <SendRounded fontSize="small" color="primary" />
          <Typography sx={{ fontWeight: 600 }}>Send dashboard to Slack</Typography>
          <IconButton size="small" onClick={() => setSlackOpen(false)} sx={{ ml: 'auto' }}>
            <CloseRounded fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers sx={{ display: 'flex', flexDirection: 'column', gap: 1.75, pt: 2 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <PictureAsPdfRounded color="error" />
            <Box>
              <Typography variant="body2" sx={{ fontWeight: 600 }}>{fileBase}.pdf</Typography>
              <Typography variant="caption" color="text.secondary">{panels.length} charts · clean printed report</Typography>
            </Box>
          </Box>
          <FormControl size="small" fullWidth disabled={chLoading}>
            <InputLabel>Channel</InputLabel>
            <Select label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)}>
              {chLoading && <MenuItem value=""><CircularProgress size={14} /></MenuItem>}
              {channels.map((c) => <MenuItem key={c.id} value={c.id}>#{c.name}</MenuItem>)}
              {!chLoading && !channels.length && <MenuItem value="" disabled>No channels (connect Slack)</MenuItem>}
            </Select>
          </FormControl>
          <TextField size="small" fullWidth multiline maxRows={3} label="Message (optional)"
            value={message} onChange={(e) => setMessage(e.target.value)} />
        </DialogContent>
        <DialogActions sx={{ px: 2, py: 1.25 }}>
          <Button onClick={() => setSlackOpen(false)} sx={{ textTransform: 'none' }}>Cancel</Button>
          <Button variant="contained" onClick={confirmSend} disabled={!channel}
            startIcon={<SendRounded sx={{ fontSize: 16 }} />}
            sx={{ textTransform: 'none' }}>
            Confirm &amp; Send
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
