/**
 * ChartView — Chart.js renderer for the F4 dynamic visualization spec.
 *
 * The backend (`app/database_comm/charts.py`) streams a tiny `ChartSpec`; the rows come
 * from the already-fetched result set. Rendering is done with Chart.js (the same library
 * the reference NexusDB project uses for 2D charts), driven by config builders ported
 * 1:1 from `Test_db_comm/static/charts.js` — bar / line / area / pie / doughnut / scatter
 * / histogram, plus KPI scorecards. (3D/GL types from the reference were intentionally
 * dropped, so Plotly/ECharts aren't needed.)
 *
 * Contract: never throws. If a type can't be built for the data, it shows a small note
 * and the parent keeps the data table available.
 */

import { useEffect, useMemo, useRef } from 'react';
import { Box, Typography, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import Chart, { type ChartConfiguration } from 'chart.js/auto';
import type { ChartSpec, ChartType } from '@/stores/useDatabaseStore';

// Palette that reads well on both light and dark themes.
const PALETTE = [
  '#6366F1', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6',
  '#EC4899', '#06B6D4', '#F97316', '#3B82F6', '#84CC16',
];

// Sample size for numeric/categorical inference (full result is still charted).
const SAMPLE = 200;

interface ThemeColors { axis: string; grid: string; subtle: string; paper: string }

// ── value helpers (ported from charts.js) ───────────────────────────────────────
function toNum(v: unknown): number {
  if (v === null || v === undefined || typeof v === 'boolean') return NaN;
  if (typeof v === 'number') return v;
  const n = parseFloat(String(v).replace(/,/g, ''));
  return Number.isNaN(n) ? NaN : n;
}

function fmtNum(v: unknown): string {
  const n = toNum(v);
  if (Number.isNaN(n)) return String(v == null ? '' : v);
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function hexA(hex: string, a: number): string {
  const h = hex.replace('#', '');
  const r = parseInt(h.substr(0, 2), 16);
  const g = parseInt(h.substr(2, 2), 16);
  const b = parseInt(h.substr(4, 2), 16);
  return `rgba(${r},${g},${b},${a})`;
}

function colorAt(i: number, a?: number): string {
  const c = PALETTE[i % PALETTE.length];
  return a === undefined ? c : hexA(c, a);
}

type Row = Record<string, unknown>;

// Infer numeric vs categorical columns straight from the rows.
function inferCols(rows: Row[]): { cols: string[]; nums: string[]; cats: string[] } {
  const cols = Object.keys(rows[0] || {});
  const nums: string[] = [];
  const cats: string[] = [];
  cols.forEach((c) => {
    const vals = rows.slice(0, SAMPLE).map((r) => r[c]).filter((v) => v !== null && v !== undefined);
    if (vals.length && vals.every((v) => typeof v !== 'boolean' && !Number.isNaN(toNum(v)))) nums.push(c);
    else cats.push(c);
  });
  return { cols, nums, cats };
}

// ── Chart.js option builders (ported, theme-aware) ───────────────────────────────
function baseOptions(title: string, tc: ThemeColors, showLegend = true, horizontal = false): ChartConfiguration['options'] {
  // Power-BI-style: gridlines only on the VALUE axis, none on the category axis.
  const valueAxis = { ticks: { color: tc.axis, font: { size: 11 } }, grid: { color: tc.grid }, border: { display: false }, beginAtZero: true };
  const catAxis = { ticks: { color: tc.axis, maxRotation: horizontal ? 0 : 45, autoSkip: true, maxTicksLimit: 24, font: { size: 11 } }, grid: { display: false } };
  return {
    indexAxis: horizontal ? 'y' : 'x',
    responsive: true,
    maintainAspectRatio: false,
    animation: { duration: 400 },
    plugins: {
      legend: { display: showLegend, labels: { color: tc.axis, boxWidth: 12, font: { size: 11 }, usePointStyle: true } },
      title: title ? { display: true, text: title, color: tc.axis, font: { size: 14, weight: 600 }, padding: { bottom: 10 } } : { display: false },
      tooltip: { padding: 10, cornerRadius: 8, titleFont: { size: 12 }, bodyFont: { size: 12 } },
    },
    scales: horizontal ? { x: valueAxis, y: catAxis } : { x: catAxis, y: valueAxis },
  };
}

function pieOptions(title: string, tc: ThemeColors): ChartConfiguration['options'] {
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: { duration: 300 },
    plugins: {
      legend: { position: 'right', labels: { color: tc.axis, boxWidth: 12, font: { size: 11 } } },
      title: title ? { display: true, text: title, color: tc.axis } : { display: false },
    },
  };
}

function xyOptions(xf: string, yf: string, tc: ThemeColors): ChartConfiguration['options'] {
  const o = baseOptions('', tc) as Record<string, any>;
  o.scales.x.title = { display: true, text: xf, color: tc.subtle };
  o.scales.y.title = { display: true, text: yf, color: tc.subtle };
  o.scales.x.type = 'linear';
  return o;
}

// ── Chart.js dataset / config builders (ported) ──────────────────────────────────
function mkDataset(kind: string, label: string, data: (number | null)[], i: number): any {
  const c = colorAt(i);
  if (kind === 'line' || kind === 'area') {
    return {
      label, data, borderColor: c, backgroundColor: hexA(c, kind === 'area' ? 0.25 : 0.1),
      fill: kind === 'area', tension: 0.3, pointRadius: 3, borderWidth: 2,
    };
  }
  return { label, data, backgroundColor: hexA(c, 0.75), borderColor: c, borderWidth: 1, borderRadius: 6, maxBarThickness: 56 };
}

function buildCategory(
  kind: string, rows: Row[], x: string, ys: string[], series: string | null,
  title: string, tc: ThemeColors,
): ChartConfiguration | null {
  let labels: string[];
  let datasets: any[];
  if (series) {
    // pivot: unique x as labels, one dataset per series value
    labels = [...new Set(rows.map((r) => String(r[x] == null ? '' : r[x])))];
    const seriesVals = [...new Set(rows.map((r) => String(r[series] == null ? '' : r[series])))];
    const yf = ys[0];
    datasets = seriesVals.map((sv, i) => {
      const map: Record<string, number> = {};
      rows.forEach((r) => {
        if (String(r[series] == null ? '' : r[series]) === sv) map[String(r[x] == null ? '' : r[x])] = toNum(r[yf]);
      });
      return mkDataset(kind, sv, labels.map((l) => (Number.isNaN(map[l]) ? null : map[l])), i);
    });
  } else {
    labels = rows.map((r) => String(r[x] == null ? '' : r[x]));
    datasets = ys.map((yf, i) => mkDataset(kind, yf, rows.map((r) => toNum(r[yf])), i));
  }
  if (!datasets.length) return null;
  // Single-series bar → colour each bar from the palette (Power-BI look) and hide
  // the redundant one-item legend. Multi-series keeps one colour per series + legend.
  const singleBar = kind === 'bar' && datasets.length === 1;
  if (singleBar) {
    const d = datasets[0];
    const pts = d.data as (number | null)[];
    d.backgroundColor = pts.map((_, i) => hexA(colorAt(i), 0.85));
    d.borderColor = pts.map((_, i) => colorAt(i));
    d.borderWidth = 0;
  }
  // Many bars or long labels read far better horizontally (Power-BI ranking style).
  const horizontal = kind === 'bar' && (labels.length > 8 || labels.some((l) => l.length > 14));
  return {
    type: (kind === 'area' ? 'line' : kind) as any,
    data: { labels, datasets },
    options: baseOptions(title, tc, datasets.length > 1, horizontal),
  };
}

function buildPie(kind: string, rows: Row[], x: string, yf: string, title: string, tc: ThemeColors): ChartConfiguration | null {
  let pairs = rows.map((r) => [String(r[x] == null ? '' : r[x]), toNum(r[yf])] as [string, number])
    .filter((p) => !Number.isNaN(p[1]));
  if (!pairs.length) return null;
  pairs.sort((a, b) => b[1] - a[1]);
  const CAP = 12;
  if (pairs.length > CAP) {
    const top = pairs.slice(0, CAP);
    const other = pairs.slice(CAP).reduce((s, p) => s + p[1], 0);
    top.push(['Other', other]);
    pairs = top;
  }
  return {
    type: kind as any,
    data: {
      labels: pairs.map((p) => p[0]),
      datasets: [{
        data: pairs.map((p) => p[1]),
        backgroundColor: pairs.map((_, i) => colorAt(i)),
        borderColor: tc.paper,
        borderWidth: 2,
      }],
    },
    options: pieOptions(title, tc),
  };
}

function buildScatter(rows: Row[], xf: string, yf: string, tc: ThemeColors): ChartConfiguration | null {
  if (!xf || !yf) return null;
  const data = rows.map((r) => ({ x: toNum(r[xf]), y: toNum(r[yf]) })).filter((p) => !Number.isNaN(p.x) && !Number.isNaN(p.y));
  if (!data.length) return null;
  return {
    type: 'scatter',
    data: { datasets: [{ label: `${yf} vs ${xf}`, data, backgroundColor: colorAt(0, 0.6), borderColor: colorAt(0) }] },
    options: xyOptions(xf, yf, tc),
  };
}

function buildHistogram(rows: Row[], col: string, title: string, tc: ThemeColors): ChartConfiguration | null {
  if (!col) return null;
  const vals = rows.map((r) => toNum(r[col])).filter((v) => !Number.isNaN(v));
  if (!vals.length) return null;
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  if (min === max) {
    return {
      type: 'bar',
      data: { labels: [fmtNum(min)], datasets: [{ label: 'count', data: [vals.length], backgroundColor: colorAt(0, 0.7), borderColor: colorAt(0), borderWidth: 1 }] },
      options: baseOptions(title, tc),
    };
  }
  const bins = Math.min(20, Math.max(5, Math.ceil(Math.sqrt(vals.length))));
  const width = (max - min) / bins;
  const counts = new Array(bins).fill(0);
  vals.forEach((v) => {
    let idx = Math.floor((v - min) / width);
    if (idx >= bins) idx = bins - 1;
    if (idx < 0) idx = 0;
    counts[idx]++;
  });
  const labels = counts.map((_, i) => `${fmtNum(min + i * width)}–${fmtNum(min + (i + 1) * width)}`);
  return {
    type: 'bar',
    data: { labels, datasets: [{ label: `${col} distribution`, data: counts, backgroundColor: colorAt(0, 0.7), borderColor: colorAt(0), borderWidth: 1 }] },
    options: baseOptions(title, tc),
  };
}

// ── Aggregation helpers — turn raw rows into something readable (Power-BI-style) ──
function distinctCount(rows: Row[], col: string): number {
  return new Set(rows.map((r) => String(r[col] ?? ''))).size;
}

// COUNT rows per category → [{[col]: label, count: n}] sorted desc.
function countBy(rows: Row[], col: string): Row[] {
  const m = new Map<string, number>();
  rows.forEach((r) => { const k = String(r[col] ?? '—'); m.set(k, (m.get(k) ?? 0) + 1); });
  return [...m.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ [col]: k, count: v }));
}

// SUM numeric measures per category (collapses duplicate categories).
function sumBy(rows: Row[], col: string, ys: string[]): Row[] {
  const m = new Map<string, Row>();
  rows.forEach((r) => {
    const k = String(r[col] ?? '—');
    let acc = m.get(k);
    if (!acc) { acc = { [col]: k }; ys.forEach((y) => { acc![y] = 0; }); m.set(k, acc); }
    ys.forEach((y) => { const n = toNum(r[y]); if (!Number.isNaN(n)) acc![y] = (acc![y] as number) + n; });
  });
  return [...m.values()];
}

// Column names that make great "group by" axes — checked first (semantic hints).
const GROUP_HINTS = ['country', 'status', 'category', 'type', 'genre', 'region', 'state',
  'city', 'department', 'gender', 'currency', 'plan', 'tier', 'segment', 'priority', 'role', 'year', 'month'];

// Choose the best categorical column to group-and-count. Skips near-unique columns
// (like names/emails) and picks a low-cardinality, ideally semantically-named one.
function pickGroupCol(rows: Row[], candidates: string[], preferred?: string): string | null {
  const n = rows.length;
  const cap = Math.min(30, Math.max(3, Math.floor(n * 0.9)));
  const scored = candidates
    .map((c) => ({ c, d: distinctCount(rows, c) }))
    .filter((x) => x.d >= 2 && x.d <= cap && x.d < n);
  if (!scored.length) return null;
  scored.sort((a, b) => {
    const ah = GROUP_HINTS.some((h) => a.c.toLowerCase().includes(h)) ? 0 : 1;
    const bh = GROUP_HINTS.some((h) => b.c.toLowerCase().includes(h)) ? 0 : 1;
    if (ah !== bh) return ah - bh;
    if (preferred === a.c) return -1;
    if (preferred === b.c) return 1;
    return a.d - b.d;
  });
  return scored[0].c;
}

// Keep the top-N categories by value; fold the rest into a single "Other" slice/bar.
function capTopN(rows: Row[], x: string, y: string, n: number): Row[] {
  if (rows.length <= n) return rows;
  const sorted = [...rows].sort((a, b) => toNum(b[y]) - toNum(a[y]));
  const top = sorted.slice(0, n);
  const other = sorted.slice(n).reduce((s, r) => s + (Number.isNaN(toNum(r[y])) ? 0 : toNum(r[y])), 0);
  if (other > 0) top.push({ [x]: 'Other', [y]: other });
  return top;
}

function buildChartJsConfig(t: ChartType, rows: Row[], spec: ChartSpec, tc: ThemeColors): ChartConfiguration | null {
  if (!rows.length) return null;
  const { cols, nums, cats } = inferCols(rows);
  const title = spec.title || '';

  // Pure-numeric charts need numeric axes — no aggregation.
  if (t === 'scatter') {
    const xf = (spec.x && nums.includes(spec.x)) ? spec.x : nums[0];
    const yf = (spec.y && spec.y[0] && nums.includes(spec.y[0])) ? spec.y[0] : (nums[1] || (nums[0] !== xf ? nums[0] : ''));
    if (!xf || !yf || xf === yf) return null;
    return buildScatter(rows, xf, yf, tc);
  }
  if (t === 'histogram') {
    const col = (spec.x && nums.includes(spec.x)) ? spec.x : nums[0];
    return col ? buildHistogram(rows, col, title, tc) : null;
  }

  // Category / measure charts (bar / line / area / pie / doughnut): resolve a label
  // axis + a NUMERIC measure, aggregating (COUNT or SUM) so the result is always
  // meaningful and readable — never a wall of raw rows.
  let x = (spec.x && cols.includes(spec.x)) ? spec.x : (cats[0] || cols[0]);
  let ys = (spec.y || []).filter((y) => nums.includes(y));   // numeric measures only
  let series = spec.series && cats.includes(spec.series) ? spec.series : null;
  let data = rows;

  if (!ys.length) {
    // No numeric measure → COUNT rows per the best category (auto group-by).
    const groupBy = pickGroupCol(rows, cats.length ? cats : cols, x);
    if (!groupBy) return null;                 // genuinely nothing to chart → table only
    data = countBy(rows, groupBy);
    x = groupBy; ys = ['count']; series = null;
  } else if (!series && cats.includes(x) && distinctCount(rows, x) < rows.length) {
    // A numeric measure with repeating categories → SUM per category.
    data = sumBy(rows, x, ys);
  }

  // Cap categories so bars/pies stay legible (top-N + "Other").
  if (!series && ys.length === 1 && (t === 'bar' || t === 'pie' || t === 'doughnut')) {
    data = capTopN(data, x, ys[0], t === 'pie' || t === 'doughnut' ? 8 : 15);
  }

  switch (t) {
    case 'bar': return buildCategory('bar', data, x, ys, series, title, tc);
    case 'line': return buildCategory('line', data, x, ys, series, title, tc);
    case 'area': return buildCategory('area', data, x, ys, series, title, tc);
    case 'pie': return buildPie('pie', data, x, ys[0], title, tc);
    case 'doughnut': return buildPie('doughnut', data, x, ys[0], title, tc);
    default: return null;
  }
}

// ── KPI scorecards (React/MUI, not Chart.js) ─────────────────────────────────────
function KpiCards({ rows, spec }: { rows: Row[]; spec: ChartSpec }) {
  const theme = useTheme();
  const row = rows[0] || {};
  let cols = (spec.y && spec.y.length) ? spec.y : Object.keys(row).filter((k) => !Number.isNaN(toNum(row[k])));
  if (!cols.length) cols = Object.keys(row);
  if (!cols.length) return null;

  return (
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1.25, justifyContent: 'center', py: 2 }}>
      {cols.map((c, i) => (
        <Box
          key={c}
          sx={{
            minWidth: 120, px: 2.5, py: 1.75, borderRadius: '12px', textAlign: 'center',
            bgcolor: alpha(PALETTE[i % PALETTE.length], 0.08),
            border: `1px solid ${alpha(PALETTE[i % PALETTE.length], 0.25)}`,
          }}
        >
          <Typography sx={{ fontSize: 26, fontWeight: 700, color: PALETTE[i % PALETTE.length], lineHeight: 1.1 }}>
            {fmtNum(row[c])}
          </Typography>
          <Typography variant="caption" sx={{ fontSize: 11, color: theme.palette.text.secondary, mt: 0.5, display: 'block' }}>
            {c}
          </Typography>
        </Box>
      ))}
    </Box>
  );
}

// ── Main component ────────────────────────────────────────────────────────────────
export default function ChartView({
  spec, columns, rows, typeOverride,
}: {
  spec: ChartSpec;
  columns: string[];
  rows: unknown[][];
  typeOverride?: ChartType;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const type = typeOverride ?? spec.type;
  // Chart-critic note: show it only while the displayed type IS the critic's final pick
  // (i.e. the user hasn't manually toggled to a different type), so the explanation matches.
  const criticNote = type === spec.type && spec.warnings && spec.warnings.length
    ? spec.warnings[0]
    : '';

  // Result rows arrive as list[list]; the ported builders expect list[dict].
  const dictRows = useMemo<Row[]>(
    () => rows.map((r) => Object.fromEntries(columns.map((c, i) => [c, r[i]]))),
    [columns, rows],
  );

  const tc: ThemeColors = useMemo(() => ({
    axis: isDark ? 'rgba(255,255,255,0.65)' : 'rgba(0,0,0,0.65)',
    grid: isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)',
    subtle: isDark ? 'rgba(255,255,255,0.45)' : 'rgba(0,0,0,0.45)',
    paper: theme.palette.background.paper,
  }), [isDark, theme.palette.background.paper]);

  const config = useMemo<ChartConfiguration | null>(() => {
    if (type === 'kpi' || type === 'table' || type === 'none') return null;
    try {
      return buildChartJsConfig(type, dictRows, spec, tc);
    } catch {
      return null;
    }
  }, [type, dictRows, spec, tc]);

  // Create / destroy the Chart.js instance whenever the config changes.
  useEffect(() => {
    if (!config || !canvasRef.current) return;
    let chart: Chart | null = null;
    try {
      chart = new Chart(canvasRef.current, config);
    } catch {
      chart = null;
    }
    return () => { try { chart?.destroy(); } catch { /* noop */ } };
  }, [config]);

  // Subtle "the chart-critic adjusted this" banner — explains an auto type change.
  const note = criticNote ? (
    <Typography
      variant="caption"
      sx={{
        display: 'block', mb: 0.75, fontSize: 11, lineHeight: 1.4,
        color: theme.palette.text.secondary,
      }}
    >
      ℹ️ {criticNote}
    </Typography>
  ) : null;

  if (type === 'kpi') {
    return <Box>{note}<KpiCards rows={dictRows} spec={spec} /></Box>;
  }

  if (!config) {
    return (
      <Box sx={{ py: 2, textAlign: 'center' }}>
        {note}
        <Typography variant="caption" color="text.disabled" sx={{ fontSize: 11 }}>
          This result can't be shown as a {type} chart — use the Table view.
        </Typography>
      </Box>
    );
  }

  return (
    <Box>
      {note}
      <Box sx={{
        position: 'relative', height: 320, p: 1.5, borderRadius: '8px',
        border: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
        bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.015)',
      }}>
        <canvas ref={canvasRef} />
      </Box>
    </Box>
  );
}
