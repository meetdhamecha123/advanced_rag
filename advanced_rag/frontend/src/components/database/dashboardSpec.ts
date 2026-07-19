/**
 * dashboardSpec — turns a query result (columns + rows) into a small, RANKED set of
 * chart tiles for the auto mini-dashboard.
 *
 * Design goals (mirrors the backend chart-critic in app/database_comm/charts.py):
 *   • Accuracy first — every tile is honesty-checked; we never emit a misleading visual
 *     (pie with too many slices, line over unordered categories, ID charted as a measure,
 *     KPI over many rows). Bad candidates are dropped, not "fixed into" nonsense.
 *   • Priority — tiles are produced in a deterministic priority order: KPI headline →
 *     the backend's VERIFIED hero chart → the best complementary view → extras. The grid
 *     shows the first few, so the most useful visuals always lead.
 *   • Complementary, not redundant — each added tile shows a DIFFERENT angle than the hero.
 *
 * Pure module — no React, no ECharts. MiniDashboard.tsx renders the tiles it returns.
 */

import type { ChartSpec } from '@/stores/useDatabaseStore';

export type DashType =
  | 'kpi'
  | 'bar' | 'line' | 'area' | 'pie' | 'doughnut'
  | 'scatter' | 'histogram'
  | 'treemap' | 'sunburst' | 'heatmap' | 'gauge'
  | 'stackedBar' | 'combo'
  | 'bar3d' | 'scatter3d';

// The kind of an auto-computed KPI — drives the scorecard's icon + accent colour.
export type KpiKind = 'count' | 'sum' | 'avg' | 'max' | 'min' | 'distinct' | 'growth' | 'text';

export interface Kpi {
  label: string;
  value: number | string;
  kind?: KpiKind;
  sub?: string;          // small caption under the value (e.g. a delta / unit)
  delta?: number;        // signed % change → coloured up/down chip
}

export interface DashTile {
  type: DashType;
  title: string;
  x?: string;            // category / temporal / first numeric (scatter)
  y?: string[];          // measure(s)
  series?: string;       // grouping category (grouped/stacked/heatmap/combo)
  z?: string;            // 3rd axis (3D) / value for heatmap
  span: 1 | 2;           // grid columns the tile occupies (2 = full width)
  note?: string;         // one-line "why this chart" / caveat
  verified?: boolean;    // true = came from the backend's critic-approved spec
  kpis?: Kpi[];          // only for type === 'kpi'
}

type Row = Record<string, unknown>;
type ColKind = 'numeric' | 'temporal' | 'categorical' | 'empty';

const SAMPLE = 200;

function toNum(v: unknown): number {
  if (v === null || v === undefined || typeof v === 'boolean') return NaN;
  if (typeof v === 'number') return v;
  const n = parseFloat(String(v).replace(/,/g, ''));
  return Number.isNaN(n) ? NaN : n;
}

function looksId(name: string): boolean {
  const n = (name || '').trim().toLowerCase();
  return n === 'id' || n.endsWith('_id') || n.endsWith(' id') || (n.length >= 3 && n.endsWith('id'));
}

// Compact number formatter (1,284 / 12.9k / 4.2M / 9.9B) — shared by charts + the KPI band.
export function fmtNum(n: number): string {
  if (!Number.isFinite(n)) return '—';
  const abs = Math.abs(n);
  if (abs >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${(n / 1e3).toFixed(1)}k`;
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

// Whether a column/measure name denotes money (→ prefix "$"). Excludes count/rate/score-like.
const MONEY_RE = /(price|revenue|sales|amount|freight|cost|payment|spend|profit|margin|gmv|turnover|earnings|income|salary|budget|value|total|paid|charge|fee|balance)/i;
export function isMoney(name: string | undefined): boolean {
  if (!name) return false;
  const n = name.toLowerCase();
  if (/(count|qty|quantity|number|_id\b|score|rating|rate|percent|pct|ratio|days?|age)/.test(n)) return false;
  return MONEY_RE.test(n);
}

function prettyName(c?: string): string {
  return (c || '').replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase()).trim();
}

// A one-line EXECUTIVE insight computed DETERMINISTICALLY from the data (no LLM call): a
// trend summary for a time series ("Freight rose 116% from 2012 to 2023, peaking in 2021"),
// or a leader/share summary for a ranking ("Beverages leads at $92.2M — 24% of total").
// Fast, free and reliable — replaces the raw "2012: … 2013: …" data dump under each chart.
export function narrate(columns: string[], rawRows: unknown[][], tile: DashTile): string {
  try {
    const cols = (columns || []).map(String);
    const rows: Row[] = (rawRows || []).map((r) => Object.fromEntries(cols.map((c, i) => [c, r[i]])));
    const x = tile.x, y = tile.y?.[0];
    if (!x || !y || rows.length < 2) return '';
    const kinds = classify(rows, cols);
    const money = isMoney(y);
    const fmt = (n: number) => (money ? '$' : '') + fmtNum(n);
    const measure = prettyName(y);

    const agg = new Map<string, number>(); const order: string[] = [];
    for (const r of rows) {
      const k = String(r[x] ?? '—');
      if (!agg.has(k)) { agg.set(k, 0); order.push(k); }
      const n = toNum(r[y]); if (!Number.isNaN(n)) agg.set(k, (agg.get(k) as number) + n);
    }
    const pairs = order.map((k) => [k, agg.get(k) as number] as [string, number]);
    if (pairs.length < 2) return '';
    const total = pairs.reduce((a, b) => a + b[1], 0);

    if (kinds[x] === 'temporal') {
      const first = pairs[0], last = pairs[pairs.length - 1];
      const peak = pairs.reduce((a, b) => (b[1] > a[1] ? b : a));
      const pct = first[1] !== 0 ? Math.round(((last[1] - first[1]) / Math.abs(first[1])) * 100) : 0;
      const dir = pct > 8 ? `rose ${Math.abs(pct)}%` : pct < -8 ? `fell ${Math.abs(pct)}%` : 'held roughly steady';
      let s = `${measure} ${dir} from ${first[0]} to ${last[0]}`;
      if (peak[0] !== last[0] && peak[0] !== first[0]) s += `, peaking in ${peak[0]} (${fmt(peak[1])})`;
      return `${s}.`;
    }
    const sorted = [...pairs].sort((a, b) => b[1] - a[1]);
    const top = sorted[0];
    const share = total > 0 ? Math.round((top[1] / total) * 100) : 0;
    const top3share = total > 0 ? Math.round((sorted.slice(0, 3).reduce((a, b) => a + b[1], 0) / total) * 100) : 0;
    let s = `${top[0]} leads at ${fmt(top[1])}`;
    if (share >= 5) s += ` (${share}% of total)`;
    if (sorted.length >= 5 && top3share >= 40) s += `; top 3 = ${top3share}%`;
    return `${s}.`;
  } catch {
    return '';
  }
}

// Year / YearMonth / Month / Quarter … are an ORDERED TIME DIMENSION, not a measure — even
// when integer-valued. Without this, "Year" gets summed ("Total Year") and drawn as a
// scatter/histogram of years, which is meaningless.
const PERIOD_TOKENS = ['yearmonth', 'year', 'month', 'quarter', 'qtr', 'week', 'period', 'fiscal'];
function looksPeriod(name: string): boolean {
  const n = (name || '').trim().toLowerCase();
  return PERIOD_TOKENS.some((t) => n.includes(t)) || n === 'date' || n.endsWith('date') || n.endsWith('_date');
}

// Boolean / flag columns (is_highest, has_paid, active flag, 0/1, true/false) are NOT a
// meaningful chart dimension — grouping a measure by a true/false flag gives a useless
// 2-bar/2-slice chart (one value ~100%). Detect them by NAME or by a strictly-boolean value
// set, and keep them out of axes (they still appear in KPIs + the table).
const BOOL_VALUES = new Set(['true', 'false', '0', '1', 'yes', 'no', 't', 'f']);
function looksBooleanName(name: string): boolean {
  const n = (name || '').trim().toLowerCase();
  return /^(is|has|was|are|had|does|did|can|should|will)_/.test(n)
    || n.endsWith('_flag') || n.startsWith('flag_') || n === 'flag'
    || n === 'is_highest' || n.endsWith('_bool') || n.endsWith('_yn');
}
function isBooleanCol(rows: Row[], col: string): boolean {
  if (looksBooleanName(col)) return true;
  const vals = new Set<string>();
  for (const r of rows) {
    const v = r[col];
    if (v === null || v === undefined || String(v) === '') continue;
    vals.add(String(v).trim().toLowerCase());
    if (vals.size > 2) return false;
  }
  return vals.size >= 1 && vals.size <= 2 && [...vals].every((v) => BOOL_VALUES.has(v));
}

const DATE_RE = /^\d{4}[-/]\d{1,2}([-/]\d{1,2})?([ T]\d{2}:\d{2}(:\d{2})?)?$|^\d{1,2}[-/]\d{1,2}[-/]\d{4}$/;
function looksTemporal(v: unknown): boolean {
  if (v instanceof Date) return true;
  if (typeof v !== 'string') return false;
  const s = v.trim();
  if (s.length < 6 || s.length > 40) return false;
  return DATE_RE.test(s) || !Number.isNaN(Date.parse(s)) && /[-/:]/.test(s);
}

export function classify(rows: Row[], cols: string[]): Record<string, ColKind> {
  const out: Record<string, ColKind> = {};
  const sample = rows.slice(0, SAMPLE);
  for (const c of cols) {
    const vals = sample.map((r) => r[c]).filter((v) => v !== null && v !== undefined);
    if (!vals.length) { out[c] = 'empty'; continue; }
    if (looksPeriod(c)) {
      // Year/Month/Quarter/… → ordered time axis, never a measure.
      out[c] = 'temporal';
    } else if (vals.every((v) => typeof v !== 'boolean' && !Number.isNaN(toNum(v)))) {
      // Identifier-like numeric columns are NOT measures — treat as categorical.
      out[c] = looksId(c) ? 'categorical' : 'numeric';
    } else if (vals.every(looksTemporal)) {
      out[c] = 'temporal';
    } else {
      out[c] = 'categorical';
    }
  }
  return out;
}

function distinct(rows: Row[], col: string | undefined): number {
  if (!col) return 0;
  return new Set(rows.map((r) => String(r[col])).filter((v) => v !== 'null' && v !== 'undefined')).size;
}

function numValues(rows: Row[], col: string | undefined): number[] {
  if (!col) return [];
  const out: number[] = [];
  for (const r of rows) { const n = toNum(r[col]); if (!Number.isNaN(n)) out.push(n); }
  return out;
}

/** Map the backend ChartSpec type onto a DashType (they mostly align). */
function heroType(spec: ChartSpec): DashType | null {
  switch (spec.type) {
    case 'bar': case 'line': case 'area': case 'pie': case 'doughnut':
    case 'scatter': case 'histogram': case 'kpi':
      return spec.type;
    default:
      return null; // 'table' | 'none' → no hero chart
  }
}

/**
 * Build the ranked tile list. `primary` is the backend's critic-verified spec (the hero).
 * Returns [] when there is nothing worth charting (caller falls back to the table).
 */
export function buildDashboard(
  columns: string[],
  rawRows: unknown[][],
  primary?: ChartSpec,
  question = '',
): DashTile[] {
  const cols = (columns || []).map(String);
  const rows: Row[] = (rawRows || []).map((r) => Object.fromEntries(cols.map((c, i) => [c, r[i]])));
  if (!rows.length || !cols.length) return [];

  const kinds = classify(rows, cols);
  const nums = cols.filter((c) => kinds[c] === 'numeric');
  const times = cols.filter((c) => kinds[c] === 'temporal');
  const allCats = cols.filter((c) => kinds[c] === 'categorical');
  // Boolean/flag columns (is_highest, has_paid, 0/1, true/false) make useless 2-value
  // charts — exclude them as a chart dimension (they stay in KPIs + the table).
  const boolCols = new Set(allCats.filter((c) => isBooleanCol(rows, c)));
  // ID-like categoricals (CustomerID, ProductID…) are NOT meaningful chart axes — they're
  // row identifiers, 1:1 with their label. Keep them out of axes; they still show in the
  // KPI/record cards and the table. This kills the "ID × Name" degenerate treemap/heatmap.
  const realCats = allCats.filter((c) => !looksId(c) && !boolCols.has(c));
  const nRows = rows.length;
  const measure = nums[0];
  const card = (c: string) => distinct(rows, c);

  // ── Single record → a clean "answer card": every column as a labeled scorecard.
  //    Charts of ONE value (treemap/heatmap/gauge/bar) are meaningless, so show none.
  if (nRows === 1) {
    const cards: Kpi[] = cols.slice(0, 6).map((c) => {
      const raw = rows[0][c];
      const n = toNum(raw);
      const numeric = kinds[c] === 'numeric' && !Number.isNaN(n);
      const value: number | string = numeric ? n : String(raw ?? '—');
      return { label: c, value, kind: numeric ? 'sum' : 'text' };
    });
    return cards.length ? [{ type: 'kpi', title: 'Result', span: 2, kpis: cards, verified: true }] : [];
  }

  // A GROUPING dimension = a low-cardinality real category whose values actually repeat
  // (each groups several rows). This is the litmus test for hierarchy / cross-tab charts:
  // CustomerID (93 distinct over 93 rows) is NOT a grouping dim; Region (4 distinct) IS.
  const groupCats = realCats.filter((c) => { const d = card(c); return d >= 2 && d <= 12 && d <= nRows / 2; });
  // Any real category works as a bar's label axis (even high-cardinality → we cap + sort).
  const labelCat = groupCats[0] ?? realCats[0];
  const cleanTitle = (s?: string | null) => {
    const t = (s || '').trim();
    return !t || /^\s*(select|with|insert|update|delete)\b/i.test(t) ? '' : t;
  };
  const heroTitle = cleanTitle(question) || cleanTitle(primary?.title) || 'Overview';

  const tiles: DashTile[] = [];
  const used = new Set<DashType>();
  const push = (t: DashTile) => { if (!used.has(t.type)) { used.add(t.type); tiles.push(t); } };

  // ── Priority 1 — KPI headline row (auto-computed, Power-BI-style scorecards) ──────
  const kpis: Kpi[] = [{ label: 'Records', value: nRows, kind: 'count' }];
  if (measure) {
    const vals = numValues(rows, measure);
    if (vals.length) {
      const sum = vals.reduce((a, b) => a + b, 0);
      const avg = sum / vals.length;
      kpis.push({ label: `Total ${measure}`, value: sum, kind: 'sum' });
      kpis.push({ label: `Avg ${measure}`, value: Math.round(avg * 100) / 100, kind: 'avg' });
      kpis.push({ label: `Max ${measure}`, value: Math.max(...vals), kind: 'max' });
      kpis.push({ label: `Min ${measure}`, value: Math.min(...vals), kind: 'min' });
      // Trend delta: with a time axis, compare the measure at the first vs last period.
      if (times[0] && nRows >= 2) {
        const first = toNum(rows[0][measure]);
        const last = toNum(rows[nRows - 1][measure]);
        if (!Number.isNaN(first) && !Number.isNaN(last) && first !== 0) {
          const delta = Math.round(((last - first) / Math.abs(first)) * 1000) / 10;
          kpis.push({ label: `${measure} latest`, value: last, kind: 'growth', delta });
        }
      }
    }
  }
  if (labelCat) kpis.push({ label: `Distinct ${labelCat}`, value: card(labelCat), kind: 'distinct' });
  push({ type: 'kpi', title: 'Summary', span: 2, kpis: kpis.slice(0, 6), verified: true });

  // ── Priority 2 — the VERIFIED hero chart from the backend critic ────────────────
  if (primary) {
    const ht = heroType(primary);
    if (ht && ht !== 'kpi') {
      // Never let a flag/ID column be the hero's category axis (false/true bars). Prefer a
      // real dimension; if there is none, a category chart degrades to a distribution.
      const px = primary.x;
      const hx = px && !looksId(px) && !boolCols.has(px) ? px : labelCat;
      const needsCat = ht !== 'scatter' && ht !== 'histogram';
      const hSeries = primary.series && !boolCols.has(primary.series) && !looksId(primary.series)
        ? primary.series : undefined;
      if (needsCat && !hx) {
        // No usable category → show the measure's distribution instead of a bogus 2-bar chart.
        if (measure && nRows >= 5) {
          push({ type: 'histogram', title: heroTitle, x: measure, y: [measure], span: 2,
            note: 'Distribution (no category to group by)', verified: true });
        }
      } else {
        push({
          type: ht,
          title: heroTitle,
          x: hx,
          y: primary.y?.length ? primary.y : (measure ? [measure] : []),
          series: hSeries,
          span: ht === 'scatter' || ht === 'histogram' ? 1 : 2,
          note: primary.critic || primary.reason,
          verified: true,
        });
      }
    }
  }

  // ── Priority 3+ — complementary angles (each guarded so it's never degenerate) ───

  // Part-to-whole: ONE grouping category (2–8 slices) + a non-negative measure.
  if (labelCat && measure && card(labelCat) >= 2 && card(labelCat) <= 8) {
    const vals = numValues(rows, measure);
    if (vals.length && vals.every((v) => v >= 0)) {
      push({ type: 'doughnut', title: `Share of ${measure} by ${labelCat}`, x: labelCat, y: [measure], span: 1,
        note: 'Part-to-whole breakdown' });
    }
  }

  // Trend over time — only when the time axis actually has ≥2 distinct real periods (a
  // single NULL/one-value "year" is a failed date extraction, not a trend).
  if (times[0] && measure && nRows >= 3 && card(times[0]) >= 2) {
    push({ type: 'line', title: `${measure} over ${times[0]}`, x: times[0], y: nums.slice(0, 3), span: 2,
      note: 'Temporal trend' });
  }

  // Hierarchy: a low-cardinality PARENT that groups several rows + a DIFFERENT child cat.
  const parent = groupCats[0];
  const child = parent ? realCats.find((c) => c !== parent && card(c) >= 2) : undefined;
  if (parent && child && nRows >= 6) {
    push({ type: 'treemap', title: `${parent} → ${child}${measure ? ` by ${measure}` : ''}`,
      x: parent, series: child, y: measure ? [measure] : [], span: 1, note: 'Nested composition' });
    push({ type: 'sunburst', title: `${parent} / ${child} rings`,
      x: parent, series: child, y: measure ? [measure] : [], span: 1, note: 'Radial hierarchy' });
  }

  // Cross-tab: needs TWO independent low-cardinality grouping dims (a real matrix).
  if (groupCats.length >= 2 && measure) {
    const [g0, g1] = groupCats;
    push({ type: 'heatmap', title: `${g0} × ${g1} — ${measure}`, x: g0, series: g1, z: measure, span: 1,
      note: 'Cross-tab density' });
    push({ type: 'stackedBar', title: `${measure} by ${g0}, stacked by ${g1}`, x: g0, series: g1, y: [measure],
      span: 2, note: 'Composition per category' });
    push({ type: 'bar3d', title: `${measure}: ${g0} × ${g1} (3D)`, x: g0, series: g1, z: measure, span: 1,
      note: '3D — drag to rotate' });
  }

  // Value + trend together → combo (bar + line) with 2 measures over a label axis.
  if (labelCat && nums.length >= 2 && card(labelCat) <= 30) {
    push({ type: 'combo', title: `${nums[0]} & ${nums[1]} by ${labelCat}`, x: labelCat, y: [nums[0], nums[1]],
      span: 2, note: 'Bar + line dual axis' });
  }

  // Correlation → 2D / 3D scatter (need enough numeric points).
  if (nums.length >= 2 && nRows >= 4) {
    push({ type: 'scatter', title: `${nums[0]} vs ${nums[1]}`, x: nums[0], y: [nums[1]], span: 1, note: 'Correlation' });
    if (nums.length >= 3 && nRows >= 6) {
      push({ type: 'scatter3d', title: `${nums[0]} · ${nums[1]} · ${nums[2]}`, x: nums[0], y: [nums[1]], z: nums[2],
        span: 1, note: '3D — drag to rotate' });
    }
  }

  // Distribution of the primary measure (needs enough varied rows to be a real histogram).
  if (measure && nRows >= 8 && card(measure) >= 5) {
    push({ type: 'histogram', title: `Distribution of ${measure}`, x: measure, y: [measure], span: 1,
      note: 'Frequency distribution' });
  }

  // Categorical comparison fallback so there's always at least one real chart.
  if (labelCat && !tiles.some((t) => ['bar', 'stackedBar', 'combo', 'line', 'area', 'pie', 'doughnut'].includes(t.type))) {
    push({ type: 'bar', title: measure ? `${measure} by ${labelCat}` : `Count by ${labelCat}`,
      x: labelCat, y: measure ? [measure] : [], span: 2, note: measure ? 'Comparison' : 'Row count per category' });
  }

  // Keep the dashboard SMALL: KPI row + up to 4 charts.
  const kpiTiles = tiles.filter((t) => t.type === 'kpi');
  const chartTiles = tiles.filter((t) => t.type !== 'kpi').slice(0, 4);
  return [...kpiTiles, ...chartTiles];
}
