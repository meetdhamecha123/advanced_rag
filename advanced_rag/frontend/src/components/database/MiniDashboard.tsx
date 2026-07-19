/**
 * MiniDashboard — an auto-generated, Power-BI-style mini dashboard (Apache ECharts).
 *
 * Given a query result (columns + rows) and the backend's verified chart spec, it renders
 * a RANKED, honesty-checked bento grid: a KPI scorecard row (auto-computed totals / averages
 * / min / max / distinct / trend), the verified hero chart, and complementary views
 * (part-to-whole, trend, hierarchy, cross-tab, correlation, 3D). The tile set + priority
 * comes from `buildDashboard` in dashboardSpec.ts; this file turns each tile into an ECharts
 * option and lays them out.
 *
 * The whole dashboard renders on its OWN "report" canvas that defaults to a LIGHT, colourful
 * look regardless of the surrounding app theme (a small ☀/☾ toggle flips just this panel to
 * dark) — so charts stay vivid and legible even inside a dark UI.
 *
 * 3D types (bar3D / scatter3D) are powered by echarts-gl (side-effect import registers them).
 * Never throws — a tile that can't be built shows a small note instead.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import 'echarts-gl';
import { Box, Typography, alpha, Tooltip, Menu, MenuItem, Checkbox, ListItemText, Divider, Slider } from '@mui/material';
import {
  LightModeRounded, DarkModeRounded, AutoAwesomeRounded,
  FilterAltRounded, KeyboardArrowDownRounded, ClearRounded, DoneAllRounded, PaletteRounded,
} from '@mui/icons-material';
import type { ChartSpec } from '@/stores/useDatabaseStore';
import { buildDashboard, classify, fmtNum, isMoney, type DashTile, type DashType, type Kpi, type KpiKind } from './dashboardSpec';
import { DASH_PALETTE as PALETTE, DASH_THEMES, paletteFor, colorsFor, type Colors, type DashMode } from './dashboardTheme';

type Row = Record<string, unknown>;

function toNum(v: unknown): number {
  if (v === null || v === undefined || typeof v === 'boolean') return NaN;
  if (typeof v === 'number') return v;
  const n = parseFloat(String(v).replace(/,/g, ''));
  return Number.isNaN(n) ? NaN : n;
}

// Currency-aware compact formatter for a given measure name. (fmtNum + isMoney are shared
// from dashboardSpec so the FullDashboard KPI band formats numbers identically.)
function fmtFor(name: string | undefined): (v: number) => string {
  return isMoney(name) ? (v: number) => `$${fmtNum(v)}` : (v: number) => fmtNum(v);
}

// Aggregate one measure by a category → label/value pairs sorted desc. `count` when no measure.
function aggByCat(rows: Row[], catCol: string, measure: string | undefined, cap = 15) {
  const m = new Map<string, { sum: number; count: number }>();
  const order: string[] = [];
  for (const r of rows) {
    const k = String(r[catCol] ?? '—');
    if (!m.has(k)) { m.set(k, { sum: 0, count: 0 }); order.push(k); }
    const g = m.get(k)!;
    g.count += 1;
    if (measure) { const n = toNum(r[measure]); if (!Number.isNaN(n)) g.sum += n; }
  }
  const pairs = order.map((k) => {
    const g = m.get(k)!;
    return [k, measure ? g.sum : g.count] as [string, number];
  });
  pairs.sort((a, b) => b[1] - a[1]);
  const top = pairs.slice(0, cap);
  return { labels: top.map((p) => p[0]), values: top.map((p) => p[1]) };
}

// Cross-tabulate: rows[cat0][cat1] → aggregated measure (or count). Caps each axis.
function crossTab(rows: Row[], c0: string, c1: string, measure: string | undefined, cap = 15) {
  const xs = [...new Set(rows.map((r) => String(r[c0] ?? '—')))].slice(0, cap);
  const ys = [...new Set(rows.map((r) => String(r[c1] ?? '—')))].slice(0, cap);
  const acc = new Map<string, number>();
  for (const r of rows) {
    const key = `${r[c0]}||${r[c1]}`;
    const cur = acc.get(key) ?? 0;
    acc.set(key, cur + (measure ? (Number.isNaN(toNum(r[measure])) ? 0 : toNum(r[measure])) : 1));
  }
  return { xs, ys, get: (xv: string, yv: string) => acc.get(`${xv}||${yv}`) ?? 0 };
}

// Nested hierarchy for treemap/sunburst: cat0 → cat1 → value(sum measure or count).
function hierarchy(rows: Row[], c0: string, c1: string, measure: string | undefined, cap = 10) {
  const top = new Map<string, Map<string, number>>();
  for (const r of rows) {
    const a = String(r[c0] ?? '—');
    const b = String(r[c1] ?? '—');
    if (!top.has(a)) top.set(a, new Map());
    const inner = top.get(a)!;
    const add = measure ? (Number.isNaN(toNum(r[measure])) ? 0 : toNum(r[measure])) : 1;
    inner.set(b, (inner.get(b) ?? 0) + add);
  }
  const parents = [...top.entries()]
    .map(([name, inner]) => ({ name, total: [...inner.values()].reduce((s, v) => s + v, 0), inner }))
    .sort((a, b) => b.total - a.total).slice(0, cap);
  return parents.map((p) => ({
    name: p.name,
    value: p.total,
    children: [...p.inner.entries()].sort((a, b) => b[1] - a[1]).slice(0, cap)
      .map(([name, value]) => ({ name, value })),
  }));
}

interface BuildCtx { rows: Row[]; dark: boolean; axis: string; grid: string; card: string; animate: boolean; palette: string[]; }

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function optionFor(tile: DashTile, ctx: BuildCtx): any {
  const { rows, axis, grid, dark, card } = ctx;
  // The active colour THEME's palette (falls back to the default). Every chart colour below
  // comes from `pal` so a theme switch instantly recolours the whole dashboard.
  const pal = ctx.palette && ctx.palette.length ? ctx.palette : PALETTE;
  // backgroundColor transparent → the tile's own card colour shows through, so charts stay
  // colourful on the light canvas without echarts' built-in dark theme washing them out.
  // Futuristic entrance: every chart GROWS / DRAWS in with a staggered ease when generated,
  // and updates re-animate smoothly. animate=false (PDF capture) renders instantly at full
  // size — otherwise html2canvas would snapshot mid-animation (bars still at 0 → blank chart).
  const animate = ctx.animate;
  const base = {
    color: pal, backgroundColor: 'transparent', textStyle: { color: axis },
    animation: animate, animationThreshold: 4000,
    animationDuration: 950, animationEasing: 'cubicOut',
    animationDelay: (idx: number) => idx * 45,
    animationDurationUpdate: 550, animationEasingUpdate: 'quinticInOut',
    tooltip: { confine: true },
  };
  // Glassy, blurred tooltip shared by every chart (interactive + premium).
  const glassy = {
    confine: true,
    backgroundColor: dark ? 'rgba(17,23,31,0.9)' : 'rgba(255,255,255,0.96)',
    borderColor: dark ? 'rgba(255,255,255,0.12)' : 'rgba(15,23,42,0.08)', borderWidth: 1,
    padding: [7, 11], textStyle: { color: dark ? '#E6EDF3' : '#0f172a', fontSize: 12 },
    extraCssText: 'border-radius:11px;box-shadow:0 10px 34px rgba(0,0,0,0.20);backdrop-filter:blur(7px);',
  };
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const tip = (trigger: string, extra: any = {}) => ({ ...glassy, trigger, ...extra });
  // Vertical gradient for a bar colour → a glossy, futuristic fill.
  const grad = (hex: string, horizontal = false) => ({
    type: 'linear', x: 0, y: 0, x2: horizontal ? 1 : 0, y2: horizontal ? 0 : 1,
    colorStops: [{ offset: 0, color: hex }, { offset: 1, color: alpha(hex, 0.5) }],
  });
  const barGlow = { emphasis: { itemStyle: { shadowBlur: 14, shadowColor: alpha(pal[0], 0.5) }, scaleSize: 4 }, emphasisDisabled: false };
  const catAxis = (data: string[], rotate = false) => ({
    type: 'category', data,
    axisLabel: { color: axis, rotate: rotate ? 30 : 0, fontSize: 10, hideOverlap: true },
    axisLine: { lineStyle: { color: grid } },
  });
  // Currency-aware value formatter for THIS tile's measure(s) — used on axis, labels, tooltips.
  const fmtV = fmtFor(tile.y?.[0] ?? tile.z);
  // splitNumber:4 + hideOverlap stop the "$0.0M$10.0M$20.0M…" tick mush on a narrow axis.
  const valAxis = () => ({ type: 'value', splitNumber: 4,
    axisLabel: { color: axis, fontSize: 10, hideOverlap: true, formatter: (v: number) => fmtV(v) },
    splitLine: { lineStyle: { color: grid } } });
  const g3d = {
    boxWidth: 100, boxDepth: 100, boxHeight: 70,
    axisLine: { lineStyle: { color: axis } }, splitLine: { lineStyle: { color: grid } },
    viewControl: { autoRotate: false, distance: 200, alpha: 20, beta: 40 },
    light: { main: { intensity: 1.3, shadow: true }, ambient: { intensity: 0.45 } },
  };
  const x = tile.x, measure = tile.y?.[0], c1 = tile.series;

  switch (tile.type) {
    case 'bar':
    case 'stackedBar':
    case 'combo': {
      if (tile.type === 'stackedBar' && x && c1) {
        const ct = crossTab(rows, x, c1, measure);
        const series = ct.ys.map((yv) => ({
          name: yv, type: 'bar', stack: 'total', emphasis: { focus: 'series' },
          data: ct.xs.map((xv) => ct.get(xv, yv)),
        }));
        return { ...base, tooltip: tip('axis', { valueFormatter: (v: number) => fmtV(v) }), legend: { type: 'scroll', bottom: 0, textStyle: { color: axis } },
          grid: { left: 8, right: 12, top: 16, bottom: 34, containLabel: true },
          xAxis: catAxis(ct.xs, true), yAxis: valAxis(), series };
      }
      if (tile.type === 'combo' && x && tile.y && tile.y.length >= 2) {
        const a = aggByCat(rows, x, tile.y[0]); // first measure aggregated by x
        // Second measure: align to the same labels.
        const secby = new Map<string, { s: number; c: number }>();
        for (const r of rows) { const k = String(r[x] ?? '—'); const n = toNum(r[tile.y[1]]);
          if (!secby.has(k)) secby.set(k, { s: 0, c: 0 }); if (!Number.isNaN(n)) { const gg = secby.get(k)!; gg.s += n; gg.c += 1; } }
        const line = a.labels.map((l) => { const gg = secby.get(l); return gg && gg.c ? gg.s / gg.c : 0; });
        return { ...base, tooltip: tip('axis', { valueFormatter: (v: number) => fmtV(v) }), legend: { bottom: 0, textStyle: { color: axis } },
          grid: { left: 8, right: 8, top: 16, bottom: 34, containLabel: true },
          xAxis: catAxis(a.labels, true), yAxis: [valAxis(), { ...valAxis(), position: 'right' }],
          series: [
            { name: tile.y[0], type: 'bar', data: a.values, itemStyle: { borderRadius: [4, 4, 0, 0] } },
            { name: tile.y[1], type: 'line', yAxisIndex: 1, smooth: true, data: line },
          ] };
      }
      // plain bar (measure by category, or count by category)
      if (!x) return note('Not enough columns for a bar chart.', axis);
      const agg = aggByCat(rows, x, measure);
      const horizontal = agg.labels.length > 8 || agg.labels.some((l) => l.length > 14);
      // Horizontal in a short tile: keep the top 12 so each bar has breathing room.
      const labels = horizontal ? agg.labels.slice(0, 12) : agg.labels;
      const values = horizontal ? agg.values.slice(0, 12) : agg.values;
      // A single measure reads best in ONE colour (multi-colour bars are noise). Only use
      // per-bar colours for a small set of categories, where they aid legibility.
      const multiColour = labels.length <= 8;
      // Category axis for a horizontal bar → truncate long names ("Uncle Bob's Organic…")
      // instead of letting them overflow or collide.
      const yCat = { ...catAxis(labels),
        axisLabel: { color: axis, fontSize: 10, hideOverlap: true, width: 104, overflow: 'truncate' as const } };
      return { ...base, tooltip: tip('axis', { valueFormatter: (v: number) => fmtV(v) }),
        grid: { left: 8, right: horizontal ? 64 : 16, top: 16, bottom: horizontal ? 8 : 30, containLabel: true },
        xAxis: horizontal ? valAxis() : catAxis(labels, true),
        yAxis: horizontal ? yCat : valAxis(),
        series: [{ type: 'bar', data: values, barMaxWidth: 40, ...barGlow,
          // Per-bar staggered grow-in so the chart "builds" as it generates.
          animationDelay: (idx: number) => idx * 55,
          ...(multiColour ? { colorBy: 'data' } : {}),
          // Value labels make it read like a real BI chart — currency-aware, and selective
          // (horizontal bars have room for more; vertical caps sooner to avoid collisions).
          label: { show: horizontal ? labels.length <= 14 : labels.length <= 12,
            position: horizontal ? 'right' : 'top', color: axis, fontSize: 10, fontWeight: 600,
            formatter: (p: { value: number }) => fmtV(p.value) },
          itemStyle: { color: multiColour ? undefined : grad(pal[0], horizontal),
            borderRadius: horizontal ? [0, 5, 5, 0] : [5, 5, 0, 0] } }] };
    }

    case 'line':
    case 'area': {
      if (!x) return note('Not enough columns for a line chart.', axis);
      const measures = tile.y?.length ? tile.y : (measure ? [measure] : []);
      // Preserve row order along x (temporal / ordinal). One series per measure.
      const labels = rows.map((r) => String(r[x] ?? ''));
      const series = measures.map((mm, si) => ({
        name: mm, type: 'line', smooth: true, showSymbol: labels.length <= 40,
        lineStyle: { width: 2.4 }, symbolSize: 7,
        areaStyle: tile.type === 'area'
          ? { opacity: 0.9, color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: alpha(pal[si % pal.length], dark ? 0.42 : 0.30) },
              { offset: 1, color: alpha(pal[si % pal.length], 0) },
            ]) }
          : undefined,
        data: rows.map((r) => toNum(r[mm])),
      }));
      // Rich hover: value + ▲/▼ % change vs the PREVIOUS period (what execs actually read).
      const deltaTip = tip('axis', {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        formatter: (ps: any[]) => {
          if (!ps || !ps.length) return '';
          const idx = ps[0].dataIndex as number;
          const head = `<div style="font-weight:700;margin-bottom:3px">${ps[0].axisValue}</div>`;
          const body = ps.map((p) => {
            const s = series.find((se) => se.name === p.seriesName);
            const prev = s && idx > 0 ? (s.data as number[])[idx - 1] : undefined;
            let delta = '';
            if (typeof prev === 'number' && Number.isFinite(prev) && prev !== 0 && Number.isFinite(p.value)) {
              const d = Math.round(((p.value - prev) / Math.abs(prev)) * 100);
              const col = d >= 0 ? '#10B981' : '#EF4444';
              delta = ` <span style="color:${col};font-weight:700">${d >= 0 ? '▲' : '▼'} ${Math.abs(d)}%</span>`;
            }
            return `<div>${p.marker} ${p.seriesName}: <b>${fmtV(p.value)}</b>${delta}</div>`;
          }).join('');
          return head + body;
        },
      });
      return { ...base, tooltip: deltaTip, legend: measures.length > 1 ? { bottom: 0, textStyle: { color: axis } } : undefined,
        grid: { left: 8, right: 12, top: 16, bottom: measures.length > 1 ? 34 : 26, containLabel: true },
        xAxis: catAxis(labels, true), yAxis: valAxis(), series };
    }

    case 'pie':
    case 'doughnut': {
      if (!x) return note('Not enough columns for a pie chart.', axis);
      const { labels, values } = aggByCat(rows, x, measure, 12);
      const data = labels.map((l, i) => ({ name: l, value: values[i] }));
      return { ...base, tooltip: tip('item', {
          formatter: (p: { name: string; value: number; percent: number }) =>
            `${p.name}: ${fmtV(p.value)} (${p.percent}%)` }),
        legend: { type: 'scroll', bottom: 0, textStyle: { color: axis }, fontSize: 10 },
        series: [{ type: 'pie', radius: tile.type === 'doughnut' ? ['45%', '72%'] : '68%', center: ['50%', '44%'],
          data, label: { color: axis, fontSize: 10, formatter: '{d}%' },
          labelLine: { length: 8, length2: 6 },
          // Bouncy scale-in as it generates + a pop-out slice on hover.
          animationType: 'scale', animationEasing: 'elasticOut', animationDuration: 1100,
          emphasis: { scale: true, scaleSize: 8, itemStyle: { shadowBlur: 16, shadowColor: dark ? 'rgba(0,0,0,0.5)' : 'rgba(15,23,42,0.22)' } },
          itemStyle: { borderColor: card, borderWidth: 2 } }] };
    }

    case 'scatter': {
      const y = tile.y?.[0];
      if (!x || !y) return note('Scatter needs two numeric columns.', axis);
      const pts = rows.map((r) => [toNum(r[x]), toNum(r[y])]).filter((p) => !Number.isNaN(p[0]) && !Number.isNaN(p[1]));
      if (!pts.length) return note('Selected columns are not numeric.', axis);
      return { ...base, tooltip: tip('item'),
        grid: { left: 8, right: 12, top: 16, bottom: 28, containLabel: true },
        xAxis: { ...valAxis(), name: x, nameTextStyle: { color: axis } },
        yAxis: { ...valAxis(), name: y, nameTextStyle: { color: axis } },
        series: [{ type: 'scatter', data: pts, symbolSize: 9, itemStyle: { opacity: 0.72 } }] };
    }

    case 'histogram': {
      const col = tile.x || measure;
      const vals = col ? rows.map((r) => toNum(r[col])).filter((n) => !Number.isNaN(n)) : [];
      if (!vals.length) return note('No numeric data to bin.', axis);
      const min = Math.min(...vals), max = Math.max(...vals);
      const bins = Math.min(20, Math.max(5, Math.ceil(Math.sqrt(vals.length))));
      const width = (max - min) / bins || 1;
      const counts = new Array(bins).fill(0);
      vals.forEach((v) => { const i = Math.min(bins - 1, Math.floor((v - min) / width)); counts[i] += 1; });
      const labels = counts.map((_, i) => fmtNum(min + i * width));
      return { ...base, tooltip: tip('axis'),
        grid: { left: 8, right: 12, top: 16, bottom: 30, containLabel: true },
        xAxis: catAxis(labels, true), yAxis: valAxis(),
        series: [{ type: 'bar', data: counts, barCategoryGap: '2%', itemStyle: { color: pal[6 % pal.length], borderRadius: [3, 3, 0, 0] } }] };
    }

    case 'treemap': {
      if (!x || !c1) return note('Treemap needs two category columns.', axis);
      return { ...base, tooltip: tip('item', { formatter: '{b}: {c}' }),
        series: [{ type: 'treemap', roam: false, data: hierarchy(rows, x, c1, measure),
          label: { color: '#fff', fontSize: 11 }, upperLabel: { show: true, height: 18, color: axis },
          levels: [{ itemStyle: { borderColor: card, borderWidth: 2, gapWidth: 2 } },
                   { itemStyle: { gapWidth: 1 } }] }] };
    }

    case 'sunburst': {
      if (!x || !c1) return note('Sunburst needs two category columns.', axis);
      return { ...base, tooltip: tip('item', { formatter: '{b}: {c}' }),
        series: [{ type: 'sunburst', radius: ['15%', '92%'], data: hierarchy(rows, x, c1, measure),
          label: { color: axis, fontSize: 10, minAngle: 8 },
          itemStyle: { borderColor: card, borderWidth: 1.5 } }] };
    }

    case 'heatmap': {
      if (!x || !c1) return note('Heatmap needs two category columns.', axis);
      const ct = crossTab(rows, x, c1, tile.z || measure);
      const data: [number, number, number][] = [];
      let maxV = 0;
      ct.xs.forEach((xv, xi) => ct.ys.forEach((yv, yi) => { const v = ct.get(xv, yv); maxV = Math.max(maxV, v); data.push([xi, yi, v]); }));
      return { ...base, tooltip: { ...glassy, position: 'top' },
        grid: { left: 8, right: 12, top: 16, bottom: 50, containLabel: true },
        xAxis: catAxis(ct.xs, true), yAxis: { ...catAxis(ct.ys), axisLabel: { color: axis, fontSize: 10 } },
        visualMap: { min: 0, max: maxV || 1, calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
          textStyle: { color: axis }, inRange: { color: dark ? ['#0b1e3a', '#3B82F6', '#F59E0B', '#EF4444'] : ['#EFF6FF', '#3B82F6', '#F59E0B', '#EF4444'] } },
        series: [{ type: 'heatmap', data, label: { show: false }, emphasis: { itemStyle: { shadowBlur: 8 } } }] };
    }

    case 'gauge': {
      const vals = measure ? rows.map((r) => toNum(r[measure])).filter((n) => !Number.isNaN(n)) : [];
      const val = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
      const max = vals.length ? Math.max(...vals) * 1.1 || 1 : 1;
      return { ...base,
        series: [{ type: 'gauge', min: 0, max, progress: { show: true, width: 14 }, axisLine: { lineStyle: { width: 14 } },
          axisLabel: { color: axis, fontSize: 9, distance: 14 }, pointer: { width: 5 },
          detail: { valueAnimation: true, color: axis, fontSize: 20, offsetCenter: [0, '68%'], formatter: (v: number) => fmtNum(v) },
          data: [{ value: Math.round(val * 100) / 100, name: measure ?? '', title: { color: axis, fontSize: 11 } }] }] };
    }

    case 'bar3d': {
      if (!x || !c1) return note('3D bar needs two category columns.', axis);
      const ct = crossTab(rows, x, c1, tile.z || measure, 20);
      const data: [number, number, number][] = [];
      ct.xs.forEach((xv, xi) => ct.ys.forEach((yv, yi) => data.push([xi, yi, ct.get(xv, yv)])));
      return { ...base, tooltip: tip('item'),
        visualMap: { show: false, min: 0, max: Math.max(1, ...data.map((d) => d[2])), dimension: 2,
          inRange: { color: ['#3B82F6', '#8B5CF6', '#EC4899', '#F59E0B'] } },
        xAxis3D: { type: 'category', data: ct.xs, name: x, nameTextStyle: { color: axis }, axisLabel: { color: axis, fontSize: 9, interval: 0 } },
        yAxis3D: { type: 'category', data: ct.ys, name: c1, nameTextStyle: { color: axis }, axisLabel: { color: axis, fontSize: 9, interval: 0 } },
        zAxis3D: { type: 'value', axisLabel: { color: axis, fontSize: 9 } },
        grid3D: g3d, series: [{ type: 'bar3D', data, shading: 'lambert', itemStyle: { opacity: 0.92 } }] };
    }

    case 'scatter3d': {
      const y = tile.y?.[0], z = tile.z;
      if (!x || !y || !z) return note('3D scatter needs three numeric columns.', axis);
      const pts = rows.map((r) => [toNum(r[x]), toNum(r[y]), toNum(r[z])]).filter((p) => p.every((v) => !Number.isNaN(v)));
      if (!pts.length) return note('Selected columns are not numeric.', axis);
      return { ...base, tooltip: tip('item'),
        xAxis3D: { type: 'value', name: x, nameTextStyle: { color: axis }, axisLabel: { color: axis, fontSize: 9 } },
        yAxis3D: { type: 'value', name: y, nameTextStyle: { color: axis }, axisLabel: { color: axis, fontSize: 9 } },
        zAxis3D: { type: 'value', name: z, nameTextStyle: { color: axis }, axisLabel: { color: axis, fontSize: 9 } },
        grid3D: g3d, series: [{ type: 'scatter3D', data: pts, symbolSize: 9, itemStyle: { opacity: 0.85 } }] };
    }

    default:
      return note('Chart unavailable.', axis);
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function note(msg: string, axis: string): any {
  return { title: { text: msg, left: 'center', top: 'middle', textStyle: { color: axis, fontSize: 12, fontWeight: 400 } } };
}

// One ECharts tile. Recreates on theme change, updates on option change.
function ChartTile({ tile, ctx, height, onPick }: { tile: DashTile; ctx: BuildCtx; height: number; onPick?: (name: string) => void }) {
  const elRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const option = useMemo(() => optionFor(tile, ctx), [tile, ctx]);
  // Keep the click handler fresh without re-initialising the chart on every filter change.
  const onPickRef = useRef(onPick);
  useEffect(() => { onPickRef.current = onPick; }, [onPick]);

  useEffect(() => {
    if (!elRef.current) return;
    // No built-in theme — colours come entirely from the option, so the same vivid palette
    // renders on both the light and dark report canvas.
    const chart = echarts.init(elRef.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    chart.setOption(option, true);
    // Power-BI cross-filter: click a bar / slice / point → filter the whole dashboard to it.
    chart.on('click', (p: { name?: string }) => {
      if (p && p.name != null && p.name !== '') onPickRef.current?.(String(p.name));
    });
    const onResize = () => chart.resize();
    window.addEventListener('resize', onResize);
    // A ResizeObserver keeps the chart sized to ITS container — the panel resize / drag / a
    // layout shift never fires window.resize, so without this the canvas overflows its box.
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(elRef.current);
    return () => { window.removeEventListener('resize', onResize); ro.disconnect(); chart.dispose(); chartRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ctx.dark]);
  useEffect(() => { chartRef.current?.setOption(option, true); chartRef.current?.resize(); }, [option]);

  // minWidth:0 lets the chart shrink inside a flex/grid cell instead of forcing overflow.
  return <Box ref={elRef} sx={{ width: '100%', minWidth: 0, height }} />;
}

// ── KPI scorecards ─────────────────────────────────────────────────────────────
const KPI_GLYPH: Record<KpiKind, string> = {
  count: '#', sum: 'Σ', avg: '⌀', max: '▲', min: '▼', distinct: '◈', growth: '↗', text: '•',
};
// Palette INDEX per KPI kind → resolved against the active theme's palette at render.
const KPI_ACCENT_IDX: Record<KpiKind, number> = {
  count: 0, sum: 8, avg: 2, max: 1, min: 3, distinct: 4, growth: 1, text: 6,
};

function KpiCard({ k, accent, C, dark }: { k: Kpi; accent: string; C: Colors; dark: boolean }) {
  const isNum = typeof k.value === 'number';
  const glyph = k.kind ? KPI_GLYPH[k.kind] : '•';
  const hasDelta = typeof k.delta === 'number' && Number.isFinite(k.delta);
  const up = (k.delta ?? 0) >= 0;
  const deltaColor = up ? '#10B981' : '#EF4444';
  return (
    <Box
      sx={{
        position: 'relative', p: 1.35, borderRadius: 2.5, overflow: 'hidden',
        bgcolor: C.card, border: `1px solid ${C.border}`,
        boxShadow: dark ? 'none' : '0 1px 2px rgba(16,24,40,0.05)',
        '&::before': {
          content: '""', position: 'absolute', left: 0, top: 0, bottom: 0, width: 3,
          background: `linear-gradient(180deg, ${accent}, ${alpha(accent, 0.55)})`,
        },
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.6 }}>
        <Box sx={{
          width: 22, height: 22, borderRadius: '7px', flexShrink: 0,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: 13, fontWeight: 800, lineHeight: 1,
          color: accent, bgcolor: alpha(accent, dark ? 0.2 : 0.12),
        }}>
          {glyph}
        </Box>
        <Typography noWrap title={k.label}
          sx={{ fontSize: 11, fontWeight: 600, color: C.sub, letterSpacing: '.01em', textTransform: 'none' }}>
          {k.label}
        </Typography>
      </Box>
      <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.75, flexWrap: 'wrap' }}>
        <Typography title={String(k.value)} noWrap
          sx={{ fontSize: isNum ? 23 : 15, fontWeight: 800, lineHeight: 1.15, color: C.ink, fontVariantNumeric: 'tabular-nums' }}>
          {isNum ? (k.kind !== 'count' && k.kind !== 'distinct' && isMoney(k.label) ? '$' : '') + fmtNum(k.value as number) : String(k.value)}
        </Typography>
        {hasDelta && (
          <Box component="span" sx={{
            display: 'inline-flex', alignItems: 'center', gap: 0.2,
            fontSize: 11, fontWeight: 700, color: deltaColor,
            px: 0.5, py: 0.1, borderRadius: 1, bgcolor: alpha(deltaColor, dark ? 0.16 : 0.1),
          }}>
            {up ? '▲' : '▼'} {Math.abs(k.delta as number)}%
          </Box>
        )}
      </Box>
    </Box>
  );
}

function KpiRow({ tile, C, dark, palette }: { tile: DashTile; C: Colors; dark: boolean; palette: string[] }) {
  return (
    <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(128px, 1fr))', gap: 1, minWidth: 0 }}>
      {(tile.kpis || []).map((k, i) => (
        <KpiCard key={`${k.label}-${i}`} k={k} C={C} dark={dark}
          accent={palette[(k.kind ? KPI_ACCENT_IDX[k.kind] : i) % palette.length]} />
      ))}
    </Box>
  );
}

// ── Light / dark toggle for the report canvas ────────────────────────────────────
// A row of colour swatches previewing a palette.
function ThemeSwatches({ cols, n = 5, border }: { cols: string[]; n?: number; border: string }) {
  return (
    <Box sx={{ display: 'inline-flex', borderRadius: '5px', overflow: 'hidden', boxShadow: `inset 0 0 0 1px ${border}` }}>
      {cols.slice(0, n).map((c, i) => <Box key={i} sx={{ width: 11, height: 14, bgcolor: c }} />)}
    </Box>
  );
}

// Colour-theme picker: a swatch button that opens a menu of curated palettes. Recolours
// every chart, KPI accent and tile marker live (and persists the choice).
function ThemePicker({ themeId, onChange, C, dark }: {
  themeId: string; onChange: (id: string) => void; C: Colors; dark: boolean;
}) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null);
  const open = Boolean(anchor);
  const current = DASH_THEMES.find((t) => t.id === themeId) || DASH_THEMES[0];
  return (
    <>
      <Tooltip title="Colour theme" arrow>
        <Box
          role="button" tabIndex={0} onClick={(e) => setAnchor(e.currentTarget)}
          onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setAnchor(e.currentTarget as HTMLElement); } }}
          sx={{
            display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'pointer', userSelect: 'none',
            px: 0.6, py: 0.35, borderRadius: 2, bgcolor: alpha(C.ink, 0.05), border: `1px solid ${C.border}`,
            '&:hover': { borderColor: alpha(current.palette[0], 0.6) },
          }}
        >
          <PaletteRounded sx={{ fontSize: 13, color: C.muted }} />
          <ThemeSwatches cols={current.palette} n={4} border={C.border} />
          <KeyboardArrowDownRounded sx={{ fontSize: 14, color: C.muted, transform: open ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
        </Box>
      </Tooltip>
      <Menu
        anchorEl={anchor} open={open} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ paper: { sx: {
          mt: 0.5, minWidth: 172, borderRadius: 2, bgcolor: C.card, color: C.ink,
          border: `1px solid ${C.border}`, boxShadow: dark ? '0 12px 32px rgba(0,0,0,.5)' : '0 12px 32px rgba(16,24,40,.16)',
        } } }}
      >
        <Typography sx={{ px: 1.25, py: 0.6, fontSize: 10, fontWeight: 700, letterSpacing: '.06em', textTransform: 'uppercase', color: C.muted }}>
          Colour theme
        </Typography>
        <Divider sx={{ borderColor: C.border }} />
        {DASH_THEMES.map((t) => {
          const on = t.id === themeId;
          return (
            <MenuItem key={t.id} dense onClick={() => { onChange(t.id); setAnchor(null); }}
              sx={{ py: 0.55, gap: 1, '&:hover': { bgcolor: alpha(t.palette[0], dark ? 0.16 : 0.08) } }}>
              <ThemeSwatches cols={t.palette} n={5} border={C.border} />
              <ListItemText primary={t.name} primaryTypographyProps={{ sx: { fontSize: 12, fontWeight: on ? 700 : 500, color: C.ink } }} />
              {on && <DoneAllRounded sx={{ fontSize: 14, color: t.palette[0] }} />}
            </MenuItem>
          );
        })}
      </Menu>
    </>
  );
}

function ModeToggle({ mode, onChange, C }: { mode: DashMode; onChange: (m: DashMode) => void; C: Colors }) {
  return (
    <Box sx={{ display: 'inline-flex', p: 0.3, borderRadius: 2, bgcolor: alpha(C.ink, 0.05), border: `1px solid ${C.border}` }}>
      {(['light', 'dark'] as const).map((m) => {
        const active = mode === m;
        const Icon = m === 'light' ? LightModeRounded : DarkModeRounded;
        return (
          <Tooltip key={m} title={`${m === 'light' ? 'Light' : 'Dark'} report`} arrow>
            <Box
              role="button" tabIndex={0} aria-pressed={active}
              onClick={() => onChange(m)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChange(m); } }}
              sx={{
                width: 26, height: 22, borderRadius: 1.5, cursor: 'pointer',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                bgcolor: active ? C.card : 'transparent',
                boxShadow: active ? '0 1px 2px rgba(0,0,0,0.15)' : 'none',
                color: active ? C.ink : C.muted, transition: 'all .15s',
              }}
            >
              <Icon sx={{ fontSize: 13 }} />
            </Box>
          </Tooltip>
        );
      })}
    </Box>
  );
}

// ── Power-BI-style slicers / filters ─────────────────────────────────────────────
// Two kinds of slicer are auto-picked:
//  • CATEGORY slicers — low-cardinality categoricals (a handful of distinct values), never
//    a near-unique key → a multi-select dropdown.
//  • RANGE slicers — numeric measures with a real spread → a min–max range slider.
// So a result made only of ids + names + a measure (no category to slice) still gets an
// interactive filter on its numbers. Capped so the bar never becomes a wall of controls.
export interface NumSlicer { col: string; min: number; max: number }
function pickSlicers(rows: unknown[][], columns: string[]): { cats: string[]; nums: NumSlicer[] } {
  if (rows.length < 4) return { cats: [], nums: [] };
  const dict = rows.map((r) => Object.fromEntries(columns.map((c, i) => [c, r[i]])));
  const kinds = classify(dict, columns);
  const cats: { col: string; n: number }[] = [];
  const nums: NumSlicer[] = [];
  for (const c of columns) {
    if (kinds[c] === 'categorical') {
      const set = new Set<string>();
      for (const r of dict) {
        const v = r[c];
        if (v !== null && v !== undefined && String(v) !== '') set.add(String(v));
      }
      const n = set.size;
      if (n >= 2 && n <= 24 && n <= rows.length * 0.9) cats.push({ col: c, n });
    } else if (kinds[c] === 'numeric') {
      const vals: number[] = [];
      for (const r of dict) { const n = toNum(r[c]); if (!Number.isNaN(n)) vals.push(n); }
      if (vals.length >= 4 && new Set(vals).size >= 4) {
        const min = Math.min(...vals), max = Math.max(...vals);
        if (max > min) nums.push({ col: c, min, max });
      }
    }
  }
  cats.sort((a, b) => a.n - b.n);
  const catCols = cats.slice(0, 4).map((s) => s.col);
  // Keep the whole bar to ~4 controls: categories first, fill the rest with ranges.
  const numCols = nums.slice(0, Math.max(1, 4 - catCols.length));
  return { cats: catCols, nums: numCols };
}

// Compact number for the range labels (reuses the KPI formatter shape).
function niceNum(n: number): string {
  if (!Number.isFinite(n)) return '—';
  if (Number.isInteger(n)) return fmtNum(n);
  return fmtNum(Math.round(n * 100) / 100);
}

function distinctValues(rows: unknown[][], idx: number): string[] {
  const set = new Set<string>();
  for (const r of rows) {
    const v = r[idx];
    if (v !== null && v !== undefined && String(v) !== '') set.add(String(v));
  }
  return [...set].sort((a, b) => {
    const na = Number(a), nb = Number(b);
    if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
    return a.localeCompare(b);
  });
}

// One slicer = a labelled multi-select dropdown scoped to the report canvas theme.
function Slicer({ col, values, selected, onChange, C, dark }: {
  col: string; values: string[]; selected: string[];
  onChange: (next: string[]) => void; C: Colors; dark: boolean;
}) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null);
  const open = Boolean(anchor);
  const active = selected.length > 0;
  const label = selected.length === 0 ? 'All'
    : selected.length === 1 ? selected[0]
    : `${selected.length} selected`;
  const toggle = (v: string) =>
    onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);

  return (
    <>
      <Box
        role="button" tabIndex={0} onClick={(e) => setAnchor(e.currentTarget)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setAnchor(e.currentTarget as HTMLElement); } }}
        sx={{
          display: 'inline-flex', alignItems: 'center', gap: 0.5, maxWidth: 200,
          px: 0.9, py: 0.45, borderRadius: 1.75, cursor: 'pointer', userSelect: 'none',
          fontSize: 11.5, lineHeight: 1.3, transition: 'all .15s',
          bgcolor: active ? alpha(PALETTE[0], dark ? 0.22 : 0.1) : C.card,
          border: `1px solid ${active ? alpha(PALETTE[0], 0.55) : C.border}`,
          color: C.ink,
          '&:hover': { borderColor: alpha(PALETTE[0], 0.6) },
        }}
      >
        <FilterAltRounded sx={{ fontSize: 13, color: active ? PALETTE[0] : C.muted }} />
        <Typography component="span" sx={{ fontSize: 11.5, fontWeight: 700, color: C.ink }}>{col}</Typography>
        <Typography component="span" noWrap sx={{ fontSize: 11.5, color: active ? PALETTE[0] : C.sub, maxWidth: 96 }}>
          {label}
        </Typography>
        <KeyboardArrowDownRounded sx={{ fontSize: 15, color: C.muted, transform: open ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
      </Box>
      <Menu
        anchorEl={anchor} open={open} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        transformOrigin={{ vertical: 'top', horizontal: 'left' }}
        slotProps={{ paper: {
          sx: {
            mt: 0.5, maxHeight: 320, minWidth: 176, borderRadius: 2, overflow: 'hidden',
            bgcolor: C.card, color: C.ink, border: `1px solid ${C.border}`,
            boxShadow: dark ? '0 12px 32px rgba(0,0,0,.5)' : '0 12px 32px rgba(16,24,40,.16)',
          },
        } }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', px: 1.25, py: 0.75 }}>
          <Typography sx={{ fontSize: 10.5, fontWeight: 700, letterSpacing: '.04em', textTransform: 'uppercase', color: C.muted }}>
            {col}
          </Typography>
          {active && (
            <Box role="button" onClick={() => onChange([])} sx={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 0.25, color: PALETTE[0], fontSize: 10.5, fontWeight: 700 }}>
              <ClearRounded sx={{ fontSize: 12 }} /> Clear
            </Box>
          )}
        </Box>
        <Divider sx={{ borderColor: C.border }} />
        {values.map((v) => {
          const on = selected.includes(v);
          return (
            <MenuItem key={v} dense onClick={() => toggle(v)}
              sx={{ py: 0.25, '&:hover': { bgcolor: alpha(PALETTE[0], dark ? 0.16 : 0.08) } }}>
              <Checkbox size="small" checked={on} disableRipple
                sx={{ p: 0.5, mr: 0.5, color: C.muted, '&.Mui-checked': { color: PALETTE[0] } }} />
              <ListItemText primary={v} primaryTypographyProps={{ sx: { fontSize: 12, color: C.ink } }} />
            </MenuItem>
          );
        })}
      </Menu>
    </>
  );
}

// A numeric RANGE slicer = a labelled min–max slider in a popover. `value` null = full range.
function RangeSlicer({ spec, value, onChange, C, dark }: {
  spec: NumSlicer; value: [number, number] | null;
  onChange: (next: [number, number] | null) => void; C: Colors; dark: boolean;
}) {
  const [anchor, setAnchor] = useState<null | HTMLElement>(null);
  const open = Boolean(anchor);
  const active = value !== null;
  const [lo, hi] = value ?? [spec.min, spec.max];
  // Sensible step: whole numbers for integer ranges, else ~200 stops across the span.
  const span = spec.max - spec.min;
  const step = Number.isInteger(spec.min) && Number.isInteger(spec.max) && span <= 1000
    ? 1 : Math.max(span / 200, 1e-6);
  const label = active ? `${niceNum(lo)} – ${niceNum(hi)}` : 'All';

  return (
    <>
      <Box
        role="button" tabIndex={0} onClick={(e) => setAnchor(e.currentTarget)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setAnchor(e.currentTarget as HTMLElement); } }}
        sx={{
          display: 'inline-flex', alignItems: 'center', gap: 0.5, maxWidth: 220,
          px: 0.9, py: 0.45, borderRadius: 1.75, cursor: 'pointer', userSelect: 'none',
          fontSize: 11.5, lineHeight: 1.3, transition: 'all .15s',
          bgcolor: active ? alpha(PALETTE[8], dark ? 0.22 : 0.1) : C.card,
          border: `1px solid ${active ? alpha(PALETTE[8], 0.55) : C.border}`,
          color: C.ink,
          '&:hover': { borderColor: alpha(PALETTE[8], 0.6) },
        }}
      >
        <Box component="span" sx={{ fontSize: 12, color: active ? PALETTE[8] : C.muted, lineHeight: 1 }}>⇔</Box>
        <Typography component="span" sx={{ fontSize: 11.5, fontWeight: 700, color: C.ink }}>{spec.col}</Typography>
        <Typography component="span" noWrap sx={{ fontSize: 11.5, color: active ? PALETTE[8] : C.sub, maxWidth: 120 }}>
          {label}
        </Typography>
        <KeyboardArrowDownRounded sx={{ fontSize: 15, color: C.muted, transform: open ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
      </Box>
      <Menu
        anchorEl={anchor} open={open} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        transformOrigin={{ vertical: 'top', horizontal: 'left' }}
        slotProps={{ paper: {
          sx: {
            mt: 0.5, minWidth: 240, borderRadius: 2, px: 1.5, py: 1,
            bgcolor: C.card, color: C.ink, border: `1px solid ${C.border}`,
            boxShadow: dark ? '0 12px 32px rgba(0,0,0,.5)' : '0 12px 32px rgba(16,24,40,.16)',
          },
        } }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.5 }}>
          <Typography sx={{ fontSize: 10.5, fontWeight: 700, letterSpacing: '.04em', textTransform: 'uppercase', color: C.muted }}>
            {spec.col}
          </Typography>
          {active && (
            <Box role="button" onClick={() => onChange(null)} sx={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 0.25, color: PALETTE[8], fontSize: 10.5, fontWeight: 700 }}>
              <ClearRounded sx={{ fontSize: 12 }} /> Clear
            </Box>
          )}
        </Box>
        <Box sx={{ px: 0.75 }}>
          <Slider
            size="small" value={[lo, hi]} min={spec.min} max={spec.max} step={step}
            valueLabelDisplay="auto" valueLabelFormat={(v) => niceNum(v)}
            onChange={(_, v) => {
              const [a, b] = v as number[];
              onChange(a <= spec.min && b >= spec.max ? null : [a, b]);
            }}
            sx={{ color: PALETTE[8], '& .MuiSlider-rail': { opacity: 0.3 } }}
          />
          <Box sx={{ display: 'flex', justifyContent: 'space-between', mt: -0.5 }}>
            <Typography sx={{ fontSize: 10.5, color: C.muted }}>{niceNum(spec.min)}</Typography>
            <Typography sx={{ fontSize: 10.5, color: C.muted }}>{niceNum(spec.max)}</Typography>
          </Box>
        </Box>
      </Menu>
    </>
  );
}

const THEME_KEY = 'dash-theme';   // persisted colour-theme choice (localStorage)

export default function MiniDashboard({
  columns, rows, chart, question, height = 260,
  mode: controlledMode, onModeChange, toolbar = true, animate = true, heroOnly = false,
  paletteId: controlledPalette, onPaletteChange,
}: {
  columns: string[]; rows: unknown[][]; chart?: ChartSpec; question?: string; height?: number;
  mode?: DashMode; onModeChange?: (m: DashMode) => void; toolbar?: boolean;
  // animate=false → instant, full-size render for PDF capture (no mid-animation snapshot).
  animate?: boolean;
  // heroOnly → render ONLY the single best chart, bare (no KPI row / table / toolbar / slicers).
  // Used by the whole-DB FullDashboard to pack one compact chart per grid tile (BI look).
  heroOnly?: boolean;
  // Colour theme id ('vivid'|'ocean'|…). Controlled (e.g. FullDashboard themes all panels)
  // or, when omitted, self-managed + persisted, with an in-toolbar theme picker.
  paletteId?: string;
  onPaletteChange?: (id: string) => void;
}) {
  // Uncontrolled default = LIGHT (colourful report look), even when the app is dark.
  const [internalMode, setInternalMode] = useState<DashMode>('light');
  const mode = controlledMode ?? internalMode;
  const setMode = (m: DashMode) => { if (onModeChange) onModeChange(m); else setInternalMode(m); };
  const dark = mode === 'dark';
  const C = useMemo(() => colorsFor(dark), [dark]);

  // ── Colour theme (persisted; a picker in the toolbar switches it live) ──
  const [internalPalette, setInternalPalette] = useState<string>(
    () => (typeof localStorage !== 'undefined' && localStorage.getItem(THEME_KEY)) || 'vivid');
  const themeId = controlledPalette ?? internalPalette;
  const PAL = useMemo(() => paletteFor(themeId), [themeId]);
  const setThemeId = (id: string) => {
    if (onPaletteChange) onPaletteChange(id);
    else { setInternalPalette(id); try { localStorage.setItem(THEME_KEY, id); } catch { /* ignore */ } }
  };

  // ── Slicers / filters (only on the interactive report, never PDF/sub-panels) ──
  const [filters, setFilters] = useState<Record<string, string[]>>({});      // category → chosen values
  const [ranges, setRanges] = useState<Record<string, [number, number]>>({}); // numeric col → [lo, hi]
  const { cats: slicerCols, nums: numSlicers } = useMemo(
    () => (toolbar ? pickSlicers(rows, columns) : { cats: [], nums: [] as NumSlicer[] }),
    [toolbar, rows, columns],
  );
  const slicerValues = useMemo(() => {
    const m: Record<string, string[]> = {};
    for (const col of slicerCols) m[col] = distinctValues(rows, columns.indexOf(col));
    return m;
  }, [slicerCols, rows, columns]);
  const numCols = useMemo(() => numSlicers.map((n) => n.col), [numSlicers]);
  // Selections for columns that are no longer slicers (data changed underneath) are simply
  // ignored below — the active lists intersect with the current slicer columns.
  const activeFilters = useMemo(
    () => Object.entries(filters).filter(([c, v]) => v.length && slicerCols.includes(c)),
    [filters, slicerCols],
  );
  const activeRanges = useMemo(
    () => Object.entries(ranges).filter(([c]) => numCols.includes(c)),
    [ranges, numCols],
  );
  const activeCount = activeFilters.length + activeRanges.length;
  // The rows every visual actually renders — source rows narrowed by category + range slicers.
  const activeRows = useMemo(() => {
    if (!activeFilters.length && !activeRanges.length) return rows;
    return rows.filter((r) =>
      activeFilters.every(([col, vals]) => vals.includes(String(r[columns.indexOf(col)] ?? '')))
      && activeRanges.every(([col, [lo, hi]]) => {
        const n = toNum(r[columns.indexOf(col)]);
        return !Number.isNaN(n) && n >= lo && n <= hi;
      }),
    );
  }, [rows, columns, activeFilters, activeRanges]);

  const dictRows = useMemo<Row[]>(
    () => activeRows.map((r) => Object.fromEntries(columns.map((c, i) => [c, r[i]]))),
    [columns, activeRows],
  );
  // Base tiles (unfiltered) decide whether a dashboard shows at all; active tiles are what
  // we actually draw. When nothing is filtered they're identical (no rebuild).
  const baseTiles = useMemo(() => buildDashboard(columns, rows, chart, question), [columns, rows, chart, question]);
  const tiles = useMemo(
    () => (activeRows === rows ? baseTiles : buildDashboard(columns, activeRows, chart, question)),
    [activeRows, rows, baseTiles, columns, chart, question],
  );
  const ctx = useMemo<BuildCtx>(() => ({
    rows: dictRows, dark, card: C.card, axis: C.axis, grid: C.grid, animate, palette: PAL,
  }), [dictRows, dark, C, animate, PAL]);

  // Click a bar/slice whose category is a slicer column → toggle-isolate that value.
  const pickFromTile = (tile: DashTile, name: string) => {
    const col = tile.x;
    if (!col || !slicerCols.includes(col)) return;
    setFilters((f) => {
      const cur = f[col] || [];
      const isOnly = cur.length === 1 && cur[0] === name;
      return { ...f, [col]: isOnly ? [] : [name] };
    });
  };

  if (!baseTiles.length) return null;

  // heroOnly — a single bare chart for a FullDashboard grid tile. Picks the best chart
  // (the verified hero, else the first real chart), no wrapper/KPI/table/slicers.
  if (heroOnly) {
    const hero = tiles.find((t) => t.type !== 'kpi') || baseTiles.find((t) => t.type !== 'kpi');
    if (!hero) return null;
    return (
      <Box sx={{ width: '100%', minWidth: 0 }}>
        <ChartTile tile={hero} ctx={ctx} height={height} />
      </Box>
    );
  }

  const is3d = (t: DashType) => t === 'bar3d' || t === 'scatter3d';
  const chartCount = baseTiles.filter((t) => t.type !== 'kpi').length;
  // Promote a trailing lone half-tile to full width so the grid never leaves a dead cell.
  const halfIdxs = tiles.map((t, i) => ({ t, i })).filter(({ t }) => !(t.type === 'kpi' || t.span === 2)).map(({ i }) => i);
  const lastLoneHalf = halfIdxs.length % 2 === 1 ? halfIdxs[halfIdxs.length - 1] : -1;

  return (
    <Box sx={{
      bgcolor: C.page, border: `1px solid ${C.border}`, borderRadius: 3,
      p: { xs: 1.25, sm: 1.5 }, minWidth: 0, width: '100%', overflow: 'hidden',
    }}>
      {/* Canvas toolbar — brand mark + theme picker + light/dark toggle for just this dashboard */}
      {toolbar && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 1.25 }}>
          <AutoAwesomeRounded sx={{ fontSize: 15, color: PAL[0] }} />
          <Typography sx={{ fontSize: 12, fontWeight: 700, color: C.ink }}>Auto dashboard</Typography>
          <Typography sx={{ fontSize: 11, color: C.muted }}>· {chartCount} view{chartCount === 1 ? '' : 's'}</Typography>
          {activeCount > 0 && (
            <Typography sx={{ fontSize: 11, fontWeight: 700, color: PAL[0] }}>
              · {activeRows.length} of {rows.length} rows
            </Typography>
          )}
          <Box sx={{ flex: 1 }} />
          <ThemePicker themeId={themeId} onChange={setThemeId} C={C} dark={dark} />
          <ModeToggle mode={mode} onChange={setMode} C={C} />
        </Box>
      )}

      {/* Power-BI slicer bar — category multi-selects + numeric range sliders, filters every visual */}
      {toolbar && (slicerCols.length > 0 || numSlicers.length > 0) && (
        <Box sx={{
          display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 0.75, mb: 1.25, pb: 1.1,
          borderBottom: `1px dashed ${C.border}`,
        }}>
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.4, mr: 0.25 }}>
            <FilterAltRounded sx={{ fontSize: 14, color: C.muted }} />
            <Typography sx={{ fontSize: 10.5, fontWeight: 700, letterSpacing: '.05em', textTransform: 'uppercase', color: C.muted }}>
              Slicers
            </Typography>
          </Box>
          {slicerCols.map((col) => (
            <Slicer
              key={col} col={col} values={slicerValues[col] || []} dark={dark} C={C}
              selected={filters[col] || []}
              onChange={(next) => setFilters((f) => ({ ...f, [col]: next }))}
            />
          ))}
          {numSlicers.map((spec) => (
            <RangeSlicer
              key={spec.col} spec={spec} dark={dark} C={C}
              value={ranges[spec.col] ?? null}
              onChange={(next) => setRanges((rs) => {
                if (next === null) { const rest = { ...rs }; delete rest[spec.col]; return rest; }
                return { ...rs, [spec.col]: next };
              })}
            />
          ))}
          {activeCount > 0 && (
            <Box
              role="button" tabIndex={0} onClick={() => { setFilters({}); setRanges({}); }}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setFilters({}); setRanges({}); } }}
              sx={{
                display: 'inline-flex', alignItems: 'center', gap: 0.35, ml: 'auto', cursor: 'pointer',
                px: 0.85, py: 0.45, borderRadius: 1.75, fontSize: 11.5, fontWeight: 700,
                color: '#EF4444', border: `1px solid ${alpha('#EF4444', 0.4)}`,
                bgcolor: alpha('#EF4444', dark ? 0.14 : 0.07), transition: 'all .15s',
                '&:hover': { bgcolor: alpha('#EF4444', dark ? 0.22 : 0.12) },
              }}
            >
              <ClearRounded sx={{ fontSize: 13 }} /> Reset {activeCount}
            </Box>
          )}
        </Box>
      )}

      {/* No rows survive the current slicers — keep the bar visible so the user can reset. */}
      {tiles.length === 0 ? (
        <Box sx={{ py: 4, textAlign: 'center' }}>
          <DoneAllRounded sx={{ fontSize: 26, color: C.muted, mb: 0.5 }} />
          <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: C.sub }}>No rows match these filters</Typography>
          <Typography sx={{ fontSize: 11, color: C.muted }}>Adjust or reset the slicers above.</Typography>
        </Box>
      ) : (
      /* Bento / container grid: KPI row + hero (full) + complementary tiles (half) */
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(12, 1fr)' }, gap: { xs: 1, sm: 1.25 } }}>
        {tiles.map((tile, i) => {
          const full = tile.type === 'kpi' || tile.span === 2 || i === lastLoneHalf;
          const clickable = !!tile.x && slicerCols.includes(tile.x);
          return (
            <Box
              key={`${tile.type}-${i}`}
              sx={{
                gridColumn: { xs: '1 / -1', md: full ? '1 / -1' : 'span 6' },
                minWidth: 0,
                // Each tile rises + fades in with a stagger — the dashboard "assembles" itself.
                // Skipped for PDF capture so html2canvas never snapshots a faded/offset tile.
                ...(animate && {
                  animation: 'tileIn .45s cubic-bezier(.22,1,.36,1) both',
                  animationDelay: `${Math.min(i, 9) * 65}ms`,
                  '@keyframes tileIn': {
                    from: { opacity: 0, transform: 'translateY(10px) scale(0.985)' },
                    to: { opacity: 1, transform: 'none' },
                  },
                }),
                ...(tile.type === 'kpi'
                  ? {}
                  : {
                      p: 1.35, borderRadius: 2.5, bgcolor: C.card,
                      border: `1px solid ${C.border}`,
                      boxShadow: dark ? 'none' : '0 1px 3px rgba(16,24,40,0.06)',
                      transition: 'box-shadow .2s ease, transform .2s ease, border-color .2s ease',
                      '&:hover': {
                        boxShadow: dark ? `0 6px 24px rgba(0,0,0,0.35)` : '0 8px 26px rgba(16,24,40,0.12)',
                        borderColor: alpha(PAL[i % PAL.length], 0.5),
                        transform: 'translateY(-2px)',
                      },
                    }),
              }}
            >
              {tile.type === 'kpi' ? (
                <KpiRow tile={tile} C={C} dark={dark} palette={PAL} />
              ) : (
                <>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.75 }}>
                    <Box sx={{ width: 7, height: 7, borderRadius: '2px', flexShrink: 0, bgcolor: PAL[i % PAL.length] }} />
                    <Typography sx={{ fontWeight: 700, fontSize: 12.5, letterSpacing: '.01em', color: C.ink }} noWrap title={tile.title}>
                      {tile.title}
                    </Typography>
                    {tile.verified && (
                      <Box component="span" sx={{ fontSize: 9.5, fontWeight: 700, color: '#10B981', flexShrink: 0,
                        bgcolor: alpha('#10B981', 0.12), borderRadius: 1, px: 0.6, py: 0.1, lineHeight: 1.5 }}>
                        ✓ Verified
                      </Box>
                    )}
                    {is3d(tile.type) ? (
                      <Typography sx={{ fontSize: 9.5, ml: 'auto', flexShrink: 0, color: C.muted }}>drag to rotate</Typography>
                    ) : clickable && (
                      <Tooltip title={`Click a bar to filter by ${tile.x}`} arrow>
                        <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.3, ml: 'auto', flexShrink: 0,
                          fontSize: 9.5, fontWeight: 600, color: PAL[0], bgcolor: alpha(PAL[0], dark ? 0.18 : 0.1),
                          borderRadius: 1, px: 0.55, py: 0.15 }}>
                          <FilterAltRounded sx={{ fontSize: 11 }} /> click to filter
                        </Box>
                      </Tooltip>
                    )}
                  </Box>
                  <ChartTile tile={tile} ctx={ctx} height={height}
                    onPick={clickable ? (name) => pickFromTile(tile, name) : undefined} />
                  {tile.note && (
                    <Typography sx={{ display: 'block', mt: 0.5, fontSize: 10.5, color: C.muted }}>
                      {tile.note}
                    </Typography>
                  )}
                </>
              )}
            </Box>
          );
        })}
      </Box>
      )}
    </Box>
  );
}
