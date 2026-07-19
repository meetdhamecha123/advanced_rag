/**
 * ChartStudio — an interactive, Power-BI-style chart builder (Apache ECharts).
 *
 * Give it a result set (columns + rows) and the user can pick the chart type
 * (bar / line / area / pie / doughnut / scatter / radar / funnel + 3D bar &
 * scatter), the X / Y / Z fields, an aggregation (count / sum / avg / none) and
 * a colour theme — rendered live. Data is aggregated client-side so raw rows
 * always turn into a meaningful, readable chart.
 *
 * 3D types are powered by echarts-gl (side-effect import registers bar3D/scatter3D).
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import 'echarts-gl';
import {
  Box, MenuItem, Select, Typography, FormControl, ToggleButton, ToggleButtonGroup,
  Tooltip,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';

type Agg = 'count' | 'sum' | 'avg' | 'none';
type StudioType =
  | 'bar' | 'line' | 'area' | 'pie' | 'doughnut' | 'scatter' | 'radar' | 'funnel'
  | 'bar3d' | 'scatter3d';

const TYPES: { key: StudioType; label: string; is3d?: boolean }[] = [
  { key: 'bar', label: 'Bar' },
  { key: 'line', label: 'Line' },
  { key: 'area', label: 'Area' },
  { key: 'pie', label: 'Pie' },
  { key: 'doughnut', label: 'Doughnut' },
  { key: 'scatter', label: 'Scatter' },
  { key: 'radar', label: 'Radar' },
  { key: 'funnel', label: 'Funnel' },
  { key: 'bar3d', label: '3D Bar', is3d: true },
  { key: 'scatter3d', label: '3D Scatter', is3d: true },
];

const PALETTES: Record<string, string[]> = {
  Vivid: ['#6366F1', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6', '#EC4899', '#06B6D4', '#F97316', '#3B82F6', '#84CC16'],
  Ocean: ['#0EA5E9', '#06B6D4', '#3B82F6', '#6366F1', '#14B8A6', '#0891B2', '#2563EB', '#0D9488'],
  Sunset: ['#F97316', '#EF4444', '#EC4899', '#F59E0B', '#DB2777', '#FB7185', '#FDBA74'],
  Forest: ['#16A34A', '#65A30D', '#10B981', '#22C55E', '#84CC16', '#059669'],
  Grape: ['#8B5CF6', '#A855F7', '#D946EF', '#7C3AED', '#C026D3', '#9333EA'],
};

type Row = Record<string, unknown>;

function toNum(v: unknown): number {
  if (v === null || v === undefined || typeof v === 'boolean') return NaN;
  if (typeof v === 'number') return v;
  const n = parseFloat(String(v).replace(/,/g, ''));
  return Number.isNaN(n) ? NaN : n;
}

function looksId(name: string): boolean {
  const n = name.toLowerCase();
  return n === 'id' || n.endsWith('_id') || (n.length >= 3 && n.endsWith('id'));
}

function inferCols(rows: Row[]): { nums: string[]; cats: string[]; all: string[]; realCats: string[] } {
  const all = Object.keys(rows[0] || {});
  const nums: string[] = [];
  const cats: string[] = [];
  all.forEach((c) => {
    const vals = rows.slice(0, 200).map((r) => r[c]).filter((v) => v !== null && v !== undefined);
    const numeric = vals.length > 0 && vals.every((v) => typeof v !== 'boolean' && !Number.isNaN(toNum(v)));
    if (numeric && !looksId(c)) nums.push(c);
    else cats.push(c);
  });
  // Real (non-ID) categories, ranked by LOW cardinality first — a good default X is a
  // column whose values repeat (groups rows), not a unique-per-row identifier. Charting
  // a unique ID with COUNT gives the degenerate "every bar = 1" result.
  const realCats = cats
    .filter((c) => !looksId(c))
    .map((c) => ({ c, d: new Set(rows.slice(0, 200).map((r) => String(r[c]))).size }))
    .sort((a, b) => a.d - b.d)
    .map((x) => x.c);
  return { nums, cats, all, realCats };
}

// Aggregate a single measure by one category → sorted (desc) label/value pairs.
function agg1(rows: Row[], xCol: string, valCol: string, agg: Agg): { labels: string[]; values: number[] } {
  if (agg === 'none') {
    return { labels: rows.map((r) => String(r[xCol] ?? '')), values: rows.map((r) => toNum(r[valCol])) };
  }
  const m = new Map<string, { sum: number; count: number }>();
  const order: string[] = [];
  for (const r of rows) {
    const k = String(r[xCol] ?? '—');
    if (!m.has(k)) { m.set(k, { sum: 0, count: 0 }); order.push(k); }
    const g = m.get(k)!;
    if (agg === 'count') { g.count += 1; g.sum += 1; }
    else { const n = toNum(r[valCol]); if (!Number.isNaN(n)) { g.sum += n; g.count += 1; } }
  }
  const pairs = order.map((k) => {
    const g = m.get(k)!;
    return [k, agg === 'avg' ? (g.count ? g.sum / g.count : 0) : g.sum] as [string, number];
  });
  pairs.sort((a, b) => b[1] - a[1]);
  return { labels: pairs.map((p) => p[0]), values: pairs.map((p) => p[1]) };
}

function capTop<T>(labels: string[], values: T[], n: number): { labels: string[]; values: T[] } {
  if (labels.length <= n) return { labels, values };
  return { labels: labels.slice(0, n), values: values.slice(0, n) };
}

interface BuildArgs {
  type: StudioType; x: string; y: string; z: string; agg: Agg;
  rows: Row[]; palette: string[]; dark: boolean;
}

// Smart, DISTINCT defaults per chart type so switching type never leaves every axis
// pointing at the same column (which produced the degenerate 3D charts).
function defaultsFor(type: StudioType, nums: string[], cats: string[], all: string[], realCats: string[]): { x: string; y: string; z: string } {
  // Prefer a real (non-ID) low-cardinality category as the default X so a bar/pie groups
  // rows meaningfully instead of charting a unique identifier (→ every bar = 1).
  const pref = realCats.length ? realCats : cats;
  const c0 = pref[0] ?? cats[0] ?? all[0] ?? '';
  const c1 = pref.find((c) => c !== c0) ?? cats.find((c) => c !== c0) ?? '';
  const n0 = nums[0] ?? '';
  const n1 = nums.find((n) => n !== n0) ?? '';
  const n2 = nums.find((n) => n !== n0 && n !== n1) ?? '';
  const measure = nums[0] ?? '';
  switch (type) {
    case 'scatter': return { x: n0, y: n1 || '', z: '' };
    case 'scatter3d': return { x: n0, y: n1, z: n2 };
    case 'bar3d': return { x: c0, y: c1, z: measure };
    default: return { x: c0 || all[0] || '', y: measure || (all[1] ?? all[0] ?? ''), z: measure };
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function buildOption(a: BuildArgs): any {
  const { type, x, y, z, agg, rows, palette, dark } = a;
  const axisColor = dark ? 'rgba(255,255,255,0.78)' : 'rgba(0,0,0,0.72)';
  const splitColor = dark ? 'rgba(255,255,255,0.10)' : 'rgba(0,0,0,0.08)';
  const base = {
    color: palette,
    tooltip: { trigger: type === 'scatter' || type.endsWith('3d') ? 'item' : 'axis', confine: true },
    textStyle: { color: axisColor },
  };
  // Friendly centered message when the chosen chart can't be built from this data.
  const note = (msg: string) => ({
    title: { text: msg, left: 'center', top: 'middle', textStyle: { color: axisColor, fontSize: 13, fontWeight: 400 } },
  });

  // ── Category / measure charts ──────────────────────────────────────────────
  if (type === 'bar' || type === 'line' || type === 'area') {
    const { labels, values } = capTop(...Object.values(agg1(rows, x, y, agg)) as [string[], number[]], 30) as unknown as { labels: string[]; values: number[] };
    const horizontal = type === 'bar' && (labels.length > 8 || labels.some((l) => l.length > 14));
    const cat = { type: 'category', data: labels, axisLabel: { color: axisColor, rotate: horizontal ? 0 : (labels.length > 6 ? 35 : 0) }, axisLine: { lineStyle: { color: splitColor } } };
    const val = { type: 'value', axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: splitColor } } };
    return {
      ...base,
      grid: { left: horizontal ? 120 : 48, right: 24, top: 24, bottom: 40, containLabel: true },
      xAxis: horizontal ? val : cat,
      yAxis: horizontal ? cat : val,
      series: [{
        type: type === 'area' ? 'line' : type,
        data: values,
        smooth: type !== 'bar',
        areaStyle: type === 'area' ? { opacity: 0.25 } : undefined,
        itemStyle: { borderRadius: type === 'bar' ? (horizontal ? [0, 6, 6, 0] : [6, 6, 0, 0]) : undefined },
        // colour each bar distinctly for the single-series case
        ...(type === 'bar' ? { colorBy: 'data' } : {}),
        barMaxWidth: 48,
      }],
    };
  }

  // ── Part-to-whole ──────────────────────────────────────────────────────────
  if (type === 'pie' || type === 'doughnut' || type === 'funnel') {
    const { labels, values } = agg1(rows, x, y, agg);
    const capped = capTop(labels, values, 12);
    const data = capped.labels.map((l, i) => ({ name: l, value: capped.values[i] }));
    if (type === 'funnel') {
      return { ...base, tooltip: { trigger: 'item' }, series: [{ type: 'funnel', data, label: { color: axisColor }, left: '10%', right: '10%' }] };
    }
    return {
      ...base,
      tooltip: { trigger: 'item' },
      legend: { type: 'scroll', bottom: 0, textStyle: { color: axisColor } },
      series: [{
        type: 'pie',
        radius: type === 'doughnut' ? ['45%', '72%'] : '70%',
        center: ['50%', '46%'],
        data,
        label: { color: axisColor },
        itemStyle: { borderColor: dark ? '#0b0d10' : '#fff', borderWidth: 2 },
      }],
    };
  }

  // ── Radar ────────────────────────────────────────────────────────────────
  if (type === 'radar') {
    const { labels, values } = capTop(...Object.values(agg1(rows, x, y, agg)) as [string[], number[]], 8) as unknown as { labels: string[]; values: number[] };
    const max = Math.max(1, ...values);
    return {
      ...base,
      tooltip: { trigger: 'item' },
      radar: { indicator: labels.map((l) => ({ name: l, max })), axisName: { color: axisColor }, splitLine: { lineStyle: { color: splitColor } }, splitArea: { show: false } },
      series: [{ type: 'radar', data: [{ value: values, name: y || 'value', areaStyle: { opacity: 0.2 } }] }],
    };
  }

  // ── Scatter (2D) ───────────────────────────────────────────────────────────
  if (type === 'scatter') {
    if (!x || !y || x === y) return note('Scatter needs two different numeric columns (pick X and Y).');
    const pts = rows.map((r) => [toNum(r[x]), toNum(r[y])]).filter((p) => !Number.isNaN(p[0]) && !Number.isNaN(p[1]));
    if (!pts.length) return note('The selected X / Y are not numeric — pick numeric columns.');
    return {
      ...base,
      grid: { left: 48, right: 24, top: 24, bottom: 40, containLabel: true },
      xAxis: { type: 'value', name: x, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: splitColor } } },
      yAxis: { type: 'value', name: y, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor }, splitLine: { lineStyle: { color: splitColor } } },
      series: [{ type: 'scatter', data: pts, symbolSize: 10, itemStyle: { opacity: 0.75 } }],
    };
  }

  // ── 3D bar: two DIFFERENT categories (x, y) → aggregated value (z) ──────────
  if (type === 'bar3d') {
    if (!x || !y || x === y) return note('3D Bar needs two DIFFERENT category columns for X and Y.');
    const xs = [...new Set(rows.map((r) => String(r[x] ?? '—')))].slice(0, 20);
    const ys = [...new Set(rows.map((r) => String(r[y] ?? '—')))].slice(0, 20);
    const acc = new Map<string, { sum: number; count: number }>();
    for (const r of rows) {
      const key = `${r[x]}||${r[y]}`;
      if (!acc.has(key)) acc.set(key, { sum: 0, count: 0 });
      const g = acc.get(key)!;
      if (agg === 'count') { g.count += 1; g.sum += 1; } else { const n = toNum(r[z]); if (!Number.isNaN(n)) { g.sum += n; g.count += 1; } }
    }
    const data: [number, number, number][] = [];
    xs.forEach((xv, xi) => ys.forEach((yv, yi) => {
      const g = acc.get(`${xv}||${yv}`);
      const v = g ? (agg === 'avg' ? (g.count ? g.sum / g.count : 0) : g.sum) : 0;
      data.push([xi, yi, v]);
    }));
    return {
      ...base, tooltip: { trigger: 'item' },
      xAxis3D: { type: 'category', data: xs, name: x, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor, fontSize: 10, interval: 0 } },
      yAxis3D: { type: 'category', data: ys, name: y, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor, fontSize: 10, interval: 0 } },
      zAxis3D: { type: 'value', name: agg === 'count' ? 'count' : z, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor } },
      grid3D: {
        boxWidth: 140, boxDepth: 110, boxHeight: 80,
        axisLine: { lineStyle: { color: axisColor } }, splitLine: { lineStyle: { color: splitColor } },
        viewControl: { autoRotate: false, distance: 220, alpha: 20, beta: 40 },
        light: { main: { intensity: 1.3, shadow: true }, ambient: { intensity: 0.45 } },
      },
      series: [{ type: 'bar3D', data, shading: 'lambert', label: { show: false }, itemStyle: { opacity: 0.92 } }],
    };
  }

  // ── 3D scatter: three DIFFERENT numeric axes ───────────────────────────────
  if (type === 'scatter3d') {
    if (!x || !y || !z || new Set([x, y, z]).size < 3) {
      return note('3D Scatter needs three DIFFERENT numeric columns for X, Y and Z.');
    }
    const pts = rows.map((r) => [toNum(r[x]), toNum(r[y]), toNum(r[z])])
      .filter((p) => p.every((v) => !Number.isNaN(v)));
    if (!pts.length) return note('The selected X / Y / Z are not numeric — pick numeric columns.');
    return {
      ...base, tooltip: { trigger: 'item' },
      xAxis3D: { type: 'value', name: x, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor } },
      yAxis3D: { type: 'value', name: y, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor } },
      zAxis3D: { type: 'value', name: z, nameTextStyle: { color: axisColor }, axisLabel: { color: axisColor } },
      grid3D: {
        boxWidth: 140, boxDepth: 110, boxHeight: 80,
        axisLine: { lineStyle: { color: axisColor } }, splitLine: { lineStyle: { color: splitColor } },
        viewControl: { autoRotate: false, distance: 220, alpha: 20, beta: 40 },
        light: { main: { intensity: 1.3 }, ambient: { intensity: 0.45 } },
      },
      series: [{ type: 'scatter3D', data: pts, symbolSize: 10, itemStyle: { opacity: 0.85 } }],
    };
  }

  return { ...base };
}

function Field({ label, value, onChange, options, disabled }: {
  label: string; value: string; onChange: (v: string) => void; options: string[]; disabled?: boolean;
}) {
  return (
    <FormControl size="small" sx={{ minWidth: 130 }} disabled={disabled}>
      <Typography variant="caption" color="text.secondary" sx={{ mb: 0.25 }}>{label}</Typography>
      <Select value={options.includes(value) ? value : (options[0] ?? '')} onChange={(e) => onChange(e.target.value)} displayEmpty>
        {options.length === 0 && <MenuItem value="">—</MenuItem>}
        {options.map((o) => <MenuItem key={o} value={o} sx={{ fontSize: 13 }}>{o}</MenuItem>)}
      </Select>
    </FormControl>
  );
}

export default function ChartStudio({ columns, rows, height = 420 }: {
  columns: string[]; rows: unknown[][]; height?: number;
}) {
  const theme = useTheme();
  const dark = theme.palette.mode === 'dark';
  const elRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  const dictRows = useMemo<Row[]>(
    () => rows.map((r) => Object.fromEntries(columns.map((c, i) => [c, r[i]]))),
    [columns, rows],
  );
  const { nums, cats, all, realCats } = useMemo(() => inferCols(dictRows), [dictRows]);

  const [type, setType] = useState<StudioType>('bar');
  const [x, setX] = useState<string>(realCats[0] || cats[0] || all[0] || '');
  const [y, setY] = useState<string>(nums[0] || cats[1] || all[1] || all[0] || '');
  const [z, setZ] = useState<string>(nums[1] || nums[0] || all[0] || '');
  const [agg, setAgg] = useState<Agg>(nums.length ? 'sum' : 'count');
  const [paletteName, setPaletteName] = useState<string>('Vivid');

  const is3d = type === 'bar3d' || type === 'scatter3d';
  const isScatter = type === 'scatter' || type === 'scatter3d';
  // Every field can pick ANY column (max flexibility); defaults stay smart per type.
  const xOpts = all;
  const yOpts = all;
  const zOpts = all;
  const aggDisabled = isScatter; // scatter plots raw points

  const option = useMemo(
    () => buildOption({ type, x, y, z, agg: aggDisabled ? 'none' : agg, rows: dictRows, palette: PALETTES[paletteName], dark }),
    [type, x, y, z, agg, aggDisabled, dictRows, paletteName, dark],
  );

  // (re)create on theme change; update on option change.
  useEffect(() => {
    if (!elRef.current) return;
    chartRef.current?.dispose();
    chartRef.current = echarts.init(elRef.current, dark ? 'dark' : undefined, { renderer: 'canvas' });
    chartRef.current.setOption(option, true);
    const onResize = () => chartRef.current?.resize();
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chartRef.current?.dispose(); chartRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dark]);

  useEffect(() => { chartRef.current?.setOption(option, true); }, [option]);

  const ctrl = { display: 'flex', gap: 1.25, flexWrap: 'wrap' as const, alignItems: 'flex-end' };
  return (
    <Box>
      {/* Chart-type picker */}
      <ToggleButtonGroup
        size="small" exclusive value={type}
        onChange={(_, v) => {
          if (!v) return;
          setType(v);
          // Reset X/Y/Z to DISTINCT sensible fields for the new type (fixes the
          // "every axis is the same column" degenerate 3D charts).
          const d = defaultsFor(v, nums, cats, all, realCats);
          setX(d.x); setY(d.y); setZ(d.z);
          if (v === 'scatter' || v === 'scatter3d') setAgg('none');
          else if (agg === 'none') setAgg(nums.length ? 'sum' : 'count');
        }}
        sx={{ flexWrap: 'wrap', mb: 1.25, '& .MuiToggleButton-root': { textTransform: 'none', px: 1.25, py: 0.4, fontSize: 12.5 } }}
      >
        {TYPES.map((t) => (
          <ToggleButton key={t.key} value={t.key}>
            {t.is3d ? '🧊 ' : ''}{t.label}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>

      {/* Field + aggregation + palette controls */}
      <Box sx={{ ...ctrl, mb: 1.25 }}>
        <Field label={isScatter ? 'X (numeric)' : 'Category (X)'} value={x} onChange={setX} options={xOpts} />
        <Field
          label={type === 'bar3d' ? 'Y (category)' : (isScatter ? 'Y (numeric)' : 'Measure (Y)')}
          value={y} onChange={setY} options={yOpts}
        />
        {is3d && (
          <Field label={type === 'scatter3d' ? 'Z (numeric)' : 'Value (Z)'} value={z} onChange={setZ} options={zOpts} />
        )}
        <Box>
          <Typography variant="caption" color="text.secondary" sx={{ mb: 0.25, display: 'block' }}>Aggregate</Typography>
          <ToggleButtonGroup
            size="small" exclusive value={aggDisabled ? 'none' : agg}
            onChange={(_, v) => v && setAgg(v)} disabled={aggDisabled}
            sx={{ '& .MuiToggleButton-root': { textTransform: 'none', px: 1, py: 0.4, fontSize: 12 } }}
          >
            <ToggleButton value="count">Count</ToggleButton>
            <ToggleButton value="sum">Sum</ToggleButton>
            <ToggleButton value="avg">Avg</ToggleButton>
            <ToggleButton value="none">None</ToggleButton>
          </ToggleButtonGroup>
        </Box>
        <Box>
          <Typography variant="caption" color="text.secondary" sx={{ mb: 0.25, display: 'block' }}>Theme</Typography>
          <Box sx={{ display: 'flex', gap: 0.5 }}>
            {Object.entries(PALETTES).map(([name, cols]) => (
              <Tooltip key={name} title={name}>
                <Box
                  onClick={() => setPaletteName(name)}
                  sx={{
                    display: 'flex', cursor: 'pointer', borderRadius: 1, overflow: 'hidden',
                    border: `2px solid ${paletteName === name ? theme.palette.primary.main : 'transparent'}`,
                  }}
                >
                  {cols.slice(0, 4).map((c) => <Box key={c} sx={{ width: 10, height: 22, bgcolor: c }} />)}
                </Box>
              </Tooltip>
            ))}
          </Box>
        </Box>
      </Box>

      <Box
        ref={elRef}
        sx={{
          height, width: '100%', borderRadius: 1.5,
          border: `1px solid ${theme.palette.divider}`,
          bgcolor: dark ? alpha('#000', 0.18) : alpha('#fff', 0.6),
        }}
      />
      {is3d && (
        <Typography variant="caption" color="text.disabled" sx={{ mt: 0.5, display: 'block' }}>
          Drag to rotate · scroll to zoom
        </Typography>
      )}
    </Box>
  );
}
