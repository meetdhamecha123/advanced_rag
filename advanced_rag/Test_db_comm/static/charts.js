/* charts.js — dynamic visualisation layer for NexusDB Chat.
 *
 * window.Viz.render(container, rows, spec)
 *   container : DOM element to fill with the chart + a type-switcher toolbar
 *   rows      : array of row objects (the query result)
 *   spec      : chart spec from the backend (see charts.py)
 *
 * 2D charts use Chart.js; 3D charts (scatter3d, surface3d) use Plotly. Every path is
 * guarded — if anything goes wrong we degrade to a short note and leave the data table
 * (rendered by app.js) intact. Rendering NEVER throws.
 */
window.Viz = (function () {
  "use strict";

  const PALETTE = [
    "#d0bcff", "#adc6ff", "#4cd7f6", "#a078ff", "#0566d9",
    "#ffb4ab", "#6d3bd7", "#009eb9", "#d8e2ff", "#acedff",
  ];
  // Dashboard themes — color palettes selectable via the dashboard (prompt or picker).
  const THEMES = {
    aurora: ["#d0bcff", "#adc6ff", "#4cd7f6", "#a078ff", "#0566d9", "#ffb4ab", "#6d3bd7", "#009eb9"],
    ocean:  ["#4cd7f6", "#7dd3fc", "#38bdf8", "#0ea5e9", "#0566d9", "#22d3ee", "#0891b2", "#adc6ff"],
    forest: ["#34d399", "#6ee7b7", "#10b981", "#059669", "#a7f3d0", "#22c55e", "#84cc16", "#14b8a6"],
    sunset: ["#fb923c", "#ffb4ab", "#fbbf24", "#f97316", "#f43f5e", "#e11d48", "#fda4af", "#f59e0b"],
    mono:   ["#e5e1e4", "#cbc3d7", "#958ea0", "#9ca3af", "#6b7280", "#d1d5db", "#4b5563", "#a8a29e"],
  };
  // The palette in effect for the current render() call (set from spec.palette).
  let CUR_PALETTE = PALETTE;
  const AXIS = "#cbc3d7";
  const GRID = "rgba(255,255,255,0.06)";
  const PLOTLY_TYPES = new Set(["scatter3d", "surface3d"]);
  const ECHARTS_TYPES = new Set([
    "bar3d", "scattergl", "polarbar3d", "map3d", "graphgl", "globe", "bar3d_globe", "lines3d", "flowgl",
  ]);
  const HEAT = ["#0566d9", "#4cd7f6", "#d0bcff", "#ffb4ab"]; // low -> high (ECharts visualMap)
  // Noisy/gimmicky types are NEVER offered (rarely useful, visually cluttered).
  const PERMA_HIDDEN = new Set([
    "scattergl", "polarbar3d", "graphgl", "globe", "bar3d_globe", "lines3d", "flowgl",
  ]);
  // Curated 3D types: offered ONLY when the data actually suits them (see is3dSuitable).
  const CURATED_3D = new Set(["scatter3d", "surface3d", "bar3d", "map3d"]);
  // Preferred default order (kept 2D so 3D is opt-in, not surprising).
  const TYPE_PREFERENCE = ["bar", "line", "pie", "scatter", "histogram",
    "area", "doughnut", "bubble", "kpi", "heatmap", "funnel", "table"];
  // Optional external assets (loaded lazily; charts degrade gracefully if these 404).
  const WORLD_MAP_URL = "https://cdn.jsdelivr.net/npm/echarts@4.9.0/map/json/world.json";
  const EARTH_TEXTURE_URL = "https://echarts.apache.org/examples/data-gl/asset/world.topo.bathy.200401.jpg";

  // ----------------------------------------------------------------- helpers
  function toNum(v) {
    if (v === null || v === undefined || typeof v === "boolean") return NaN;
    if (typeof v === "number") return v;
    const n = parseFloat(String(v).replace(/,/g, ""));
    return isNaN(n) ? NaN : n;
  }
  function fmtNum(v) {
    const n = toNum(v);
    if (isNaN(n)) return String(v == null ? "" : v);
    return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  function hexA(hex, a) {
    const h = hex.replace("#", "");
    const r = parseInt(h.substr(0, 2), 16), g = parseInt(h.substr(2, 2), 16), b = parseInt(h.substr(4, 2), 16);
    return `rgba(${r},${g},${b},${a})`;
  }
  function color(i, a) { const c = CUR_PALETTE[i % CUR_PALETTE.length]; return a === undefined ? c : hexA(c, a); }
  function escapeH(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function note(body, text) {
    const p = document.createElement("p");
    p.className = "text-label-xs font-label-xs text-on-surface-variant py-2";
    p.textContent = text;
    body.appendChild(p);
  }
  function labelForType(t) {
    return ({
      bar: "Bar", line: "Line", area: "Area", pie: "Pie", doughnut: "Donut",
      scatter: "Scatter", bubble: "Bubble", histogram: "Histogram", kpi: "KPI",
      heatmap: "Heatmap", funnel: "Funnel", scatter3d: "3D Scatter",
      surface3d: "3D Surface", bar3d: "3D Bar", table: "Table",
      scattergl: "Scatter GL", polarbar3d: "Polar Bar", map3d: "3D Map",
      graphgl: "3D Graph", globe: "Globe", bar3d_globe: "Bars on Globe",
      lines3d: "Flight Lines", flowgl: "Flow Field",
    })[t] || t;
  }
  function btnClass(active) {
    return "px-2.5 py-1 rounded-md text-label-xs font-label-xs border transition-colors " +
      (active
        ? "bg-primary/20 border-primary/50 text-primary"
        : "bg-white/5 border-white/10 text-on-surface-variant hover:text-primary hover:border-primary/30");
  }

  // Infer numeric vs categorical columns straight from the rows (frontend fallback so the
  // switcher works even for chart types the backend didn't pre-pick).
  function inferCols(rows) {
    const cols = Object.keys(rows[0] || {});
    const nums = [], cats = [];
    cols.forEach((c) => {
      const vals = rows.slice(0, 200).map((r) => r[c]).filter((v) => v !== null && v !== undefined);
      if (vals.length && vals.every((v) => typeof v !== "boolean" && !isNaN(toNum(v)))) nums.push(c);
      else cats.push(c);
    });
    return { cols, nums, cats };
  }

  // Does a column name look geographic (for 3D map suitability)?
  function looksGeo(name) {
    return /(country|countries|nation|state|province|region|city|continent|territory)/i.test(name || "");
  }

  // A 3D chart is only "logical" when the data actually has the dimensions it needs.
  function is3dSuitable(type, rows) {
    if (!rows || rows.length < 3) return false;  // too few points for 3D
    const { nums, cats } = inferCols(rows);
    switch (type) {
      case "scatter3d": return nums.length >= 3;                       // x, y, z numeric
      case "bar3d":     return cats.length >= 2 && nums.length >= 1;   // 2 categories + measure
      case "surface3d": return cats.length >= 2 && nums.length >= 1 && rows.length >= 6;
      case "map3d":     return cats.some(looksGeo) && nums.length >= 1;
      default:          return false;
    }
  }

  // ------------------------------------------------------------- Chart.js options
  function baseOptions(title) {
    return {
      responsive: true, maintainAspectRatio: false,
      animation: { duration: 300 },
      plugins: {
        legend: { labels: { color: AXIS, boxWidth: 12, font: { size: 11 } } },
        title: title ? { display: true, text: title, color: AXIS } : { display: false },
        tooltip: { callbacks: {} },
      },
      scales: {
        x: { ticks: { color: AXIS, maxRotation: 45, autoSkip: true, maxTicksLimit: 20 }, grid: { color: GRID } },
        y: { ticks: { color: AXIS }, grid: { color: GRID }, beginAtZero: true },
      },
    };
  }
  function pieOptions(title) {
    return {
      responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
      plugins: {
        legend: { position: "right", labels: { color: AXIS, boxWidth: 12, font: { size: 11 } } },
        title: title ? { display: true, text: title, color: AXIS } : { display: false },
      },
    };
  }
  function xyOptions(xf, yf) {
    const o = baseOptions("");
    o.scales.x.title = { display: true, text: xf, color: "#958ea0" };
    o.scales.y.title = { display: true, text: yf, color: "#958ea0" };
    o.scales.x.type = "linear";
    return o;
  }

  // ------------------------------------------------------------- Chart.js builders
  function mkDataset(kind, label, data, i) {
    const c = color(i);
    if (kind === "line" || kind === "area") {
      return {
        label, data, borderColor: c, backgroundColor: hexA(c, kind === "area" ? 0.25 : 0.1),
        fill: kind === "area", tension: 0.3, pointRadius: 3, borderWidth: 2,
      };
    }
    return { label, data, backgroundColor: hexA(c, 0.7), borderColor: c, borderWidth: 1, borderRadius: 4 };
  }

  function buildCategory(kind, rows, x, ys, series, title) {
    let labels, datasets;
    if (series) {
      // pivot: unique x as labels, one dataset per series value
      labels = [...new Set(rows.map((r) => String(r[x] == null ? "" : r[x])))];
      const seriesVals = [...new Set(rows.map((r) => String(r[series] == null ? "" : r[series])))];
      const yf = ys[0];
      datasets = seriesVals.map((sv, i) => {
        const map = {};
        rows.forEach((r) => {
          if (String(r[series] == null ? "" : r[series]) === sv) map[String(r[x] == null ? "" : r[x])] = toNum(r[yf]);
        });
        return mkDataset(kind, sv, labels.map((l) => (isNaN(map[l]) ? null : map[l])), i);
      });
    } else {
      labels = rows.map((r) => String(r[x] == null ? "" : r[x]));
      datasets = ys.map((yf, i) => mkDataset(kind, yf, rows.map((r) => toNum(r[yf])), i));
    }
    if (!datasets.length) return null;
    return { type: kind === "area" ? "line" : kind, data: { labels, datasets }, options: baseOptions(title) };
  }

  function buildPie(kind, rows, x, yf, title) {
    let pairs = rows.map((r) => [String(r[x] == null ? "" : r[x]), toNum(r[yf])]).filter((p) => !isNaN(p[1]));
    if (!pairs.length) return null;
    pairs.sort((a, b) => b[1] - a[1]);
    const CAP = 12;
    if (pairs.length > CAP) {
      const top = pairs.slice(0, CAP);
      const other = pairs.slice(CAP).reduce((s, p) => s + p[1], 0);
      top.push(["Other", other]);
      pairs = top;
    }
    return {
      type: kind,
      data: {
        labels: pairs.map((p) => p[0]),
        datasets: [{ data: pairs.map((p) => p[1]), backgroundColor: pairs.map((_, i) => color(i)), borderColor: "#131315", borderWidth: 2 }],
      },
      options: pieOptions(title),
    };
  }

  function buildScatter(rows, xf, yf) {
    if (!xf || !yf) return null;
    const data = rows.map((r) => ({ x: toNum(r[xf]), y: toNum(r[yf]) })).filter((p) => !isNaN(p.x) && !isNaN(p.y));
    if (!data.length) return null;
    return {
      type: "scatter",
      data: { datasets: [{ label: `${yf} vs ${xf}`, data, backgroundColor: color(0, 0.6), borderColor: color(0) }] },
      options: xyOptions(xf, yf),
    };
  }

  function buildBubble(rows, xf, yf, rf) {
    const raw = rows.map((r) => ({ x: toNum(r[xf]), y: toNum(r[yf]), v: toNum(r[rf]) })).filter((p) => !isNaN(p.x) && !isNaN(p.y));
    if (!raw.length) return null;
    const vmax = Math.max(1, ...raw.map((p) => (isNaN(p.v) ? 0 : Math.abs(p.v))));
    const data = raw.map((p) => ({ x: p.x, y: p.y, r: 4 + (isNaN(p.v) ? 0 : Math.abs(p.v) / vmax) * 22 }));
    return {
      type: "bubble",
      data: { datasets: [{ label: `${yf} vs ${xf} (size: ${rf})`, data, backgroundColor: color(0, 0.5), borderColor: color(0) }] },
      options: xyOptions(xf, yf),
    };
  }

  function buildHistogram(rows, col, title) {
    if (!col) return null;
    const vals = rows.map((r) => toNum(r[col])).filter((v) => !isNaN(v));
    if (!vals.length) return null;
    const min = Math.min(...vals), max = Math.max(...vals);
    if (min === max) {
      return {
        type: "bar",
        data: { labels: [fmtNum(min)], datasets: [{ label: "count", data: [vals.length], backgroundColor: color(0, 0.7), borderColor: color(0), borderWidth: 1 }] },
        options: baseOptions(title),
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
      type: "bar",
      data: { labels, datasets: [{ label: `${col} distribution`, data: counts, backgroundColor: color(0, 0.7), borderColor: color(0), borderWidth: 1 }] },
      options: baseOptions(title),
    };
  }

  function buildChartJsConfig(t, rows, spec) {
    const { cols, nums, cats } = inferCols(rows);
    const x = spec.x || cats[0] || cols[0];
    const ys = (spec.y && spec.y.length) ? spec.y.filter((y) => cols.includes(y)) : (nums.length ? nums : [cols[1] || cols[0]]);
    const title = spec.title || "";
    switch (t) {
      case "bar":
      case "heatmap": // no native Chart.js heatmap -> grouped bar
        return buildCategory("bar", rows, x, ys, spec.series, title);
      case "line": return buildCategory("line", rows, x, ys, spec.series, title);
      case "area": return buildCategory("area", rows, x, ys, spec.series, title);
      case "funnel": return buildCategory("bar", rows, x, [ys[0]], null, title);
      case "pie": return buildPie("pie", rows, x, (spec.y && spec.y[0]) || ys[0], title);
      case "doughnut": return buildPie("doughnut", rows, x, (spec.y && spec.y[0]) || ys[0], title);
      case "scatter": {
        const xf = spec.x || nums[0];
        const yf = (spec.y && spec.y[0]) || nums[1] || (nums[0] !== xf ? nums[0] : null);
        if (!xf || !yf || xf === yf) return null;
        return buildScatter(rows, xf, yf);
      }
      case "bubble": {
        const xf = spec.x || nums[0], yf = (spec.y && spec.y[0]) || nums[1], rf = spec.size || nums[2];
        if (!rf) return buildScatter(rows, xf, yf);
        return buildBubble(rows, xf, yf, rf);
      }
      case "histogram": return buildHistogram(rows, spec.x || (spec.y && spec.y[0]) || nums[0], title);
      default: return null;
    }
  }

  // ------------------------------------------------------------- Plotly (3D) builders
  function layout3d(xt, yt, zt) {
    const axis = (title) => ({
      title: { text: title, font: { color: AXIS, size: 13 } },
      color: AXIS, gridcolor: GRID, zerolinecolor: "rgba(255,255,255,0.15)",
      tickfont: { color: AXIS, size: 11 }, showbackground: true,
      backgroundcolor: "rgba(255,255,255,0.02)",
    });
    return {
      autosize: true, margin: { l: 0, r: 0, t: 0, b: 0 },
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { color: AXIS, size: 12 },
      scene: {
        xaxis: axis(xt), yaxis: axis(yt), zaxis: axis(zt),
        camera: { eye: { x: 1.6, y: 1.6, z: 1.1 } },  // a clearer default viewing angle
      },
    };
  }

  function plotScatter3D(el, rows, spec) {
    const { nums } = inferCols(rows);
    const xf = spec.x || nums[0], yf = (spec.y && spec.y[0]) || nums[1], zf = spec.z || nums[2];
    if (!xf || !yf || !zf) return false;
    const x = [], y = [], z = [];
    rows.forEach((r) => {
      const a = toNum(r[xf]), b = toNum(r[yf]), c = toNum(r[zf]);
      if (!isNaN(a) && !isNaN(b) && !isNaN(c)) { x.push(a); y.push(b); z.push(c); }
    });
    if (!x.length) return false;
    window.Plotly.newPlot(el,
      [{
        type: "scatter3d", mode: "markers", x, y, z,
        marker: {
          size: 6, color: z, colorscale: "Viridis", opacity: 0.92,
          line: { width: 0.5, color: "rgba(255,255,255,0.45)" },  // outline for legibility
          colorbar: { title: { text: zf, side: "right", font: { color: AXIS, size: 11 } },
                      tickfont: { color: AXIS, size: 10 }, thickness: 12, len: 0.6, outlinewidth: 0 },
        },
        hovertemplate: `${xf}: %{x}<br>${yf}: %{y}<br>${zf}: %{z}<extra></extra>`,
      }],
      layout3d(xf, yf, zf), { responsive: true, displaylogo: false });
    return true;
  }

  function plotSurface3D(el, rows, spec) {
    const xf = spec.x, sf = spec.series, vf = (spec.y && spec.y[0]);
    if (!xf || !sf || !vf) return false;
    const xs = [...new Set(rows.map((r) => String(r[xf] == null ? "" : r[xf])))];
    const ss = [...new Set(rows.map((r) => String(r[sf] == null ? "" : r[sf])))];
    if (xs.length < 2 || ss.length < 2) return false;
    const z = ss.map((sv) => xs.map((xv) => {
      const row = rows.find((r) => String(r[xf] == null ? "" : r[xf]) === xv && String(r[sf] == null ? "" : r[sf]) === sv);
      return row ? toNum(row[vf]) : 0;
    }));
    window.Plotly.newPlot(el,
      [{
        type: "surface", x: xs, y: ss, z, colorscale: "Viridis",
        // Project contours onto the floor for depth cues / readability.
        contours: { z: { show: true, usecolormap: true, highlightcolor: "#ffffff",
                         project: { z: true } } },
        colorbar: { title: { text: vf, side: "right", font: { color: AXIS, size: 11 } },
                    tickfont: { color: AXIS, size: 10 }, thickness: 12, len: 0.6, outlinewidth: 0 },
      }],
      layout3d(xf, sf, vf), { responsive: true, displaylogo: false });
    return true;
  }

  // ------------------------------------------------------------- ECharts-GL (3D bar)
  // Returns the ECharts instance (for disposal) or null if it can't render.
  function plotBar3D(el, rows, spec) {
    if (!window.echarts) return null;
    const { cols, nums, cats } = inferCols(rows);
    const xf = spec.x || cats[0] || cols[0];
    const vf = (spec.y && spec.y[0]) || nums[0];
    const sf = spec.series;
    if (!xf || !vf) return null;

    const xCats = [...new Set(rows.map((r) => String(r[xf] == null ? "" : r[xf])))];
    let yCats, data;
    if (sf) {
      // Two categories -> full 3D grid: [xIndex, yIndex, value]
      yCats = [...new Set(rows.map((r) => String(r[sf] == null ? "" : r[sf])))];
      data = [];
      rows.forEach((r) => {
        const xi = xCats.indexOf(String(r[xf] == null ? "" : r[xf]));
        const yi = yCats.indexOf(String(r[sf] == null ? "" : r[sf]));
        const v = toNum(r[vf]);
        if (xi >= 0 && yi >= 0 && !isNaN(v)) data.push([xi, yi, v]);
      });
    } else {
      // Single category -> one row of 3D bars
      yCats = [vf];
      data = [];
      xCats.forEach((xv, xi) => {
        const row = rows.find((r) => String(r[xf] == null ? "" : r[xf]) === xv);
        const v = row ? toNum(row[vf]) : NaN;
        if (!isNaN(v)) data.push([xi, 0, v]);
      });
    }
    if (!data.length) return null;

    const chart = window.echarts.init(el, null, { renderer: "canvas" });
    const vmax = Math.max(1, ...data.map((d) => d[2]));
    chart.setOption({
      backgroundColor: "transparent",
      tooltip: {
        formatter: (p) =>
          `${xCats[p.value[0]]}${sf ? " / " + yCats[p.value[1]] : ""}<br/>${vf}: ${fmtNum(p.value[2])}`,
      },
      visualMap: {
        max: vmax, min: 0, dimension: 2, calculable: true,
        inRange: { color: HEAT }, textStyle: { color: AXIS }, right: 4, bottom: 8,
      },
      xAxis3D: { type: "category", data: xCats, name: xf, axisLabel: { color: AXIS }, nameTextStyle: { color: AXIS } },
      yAxis3D: { type: "category", data: yCats, name: sf || "", axisLabel: { color: AXIS }, nameTextStyle: { color: AXIS } },
      zAxis3D: { type: "value", name: vf, axisLabel: { color: AXIS }, nameTextStyle: { color: AXIS } },
      grid3D: {
        boxWidth: 100, boxDepth: sf ? 80 : 25,
        viewControl: { autoRotate: false, distance: 200 },
        light: { main: { intensity: 1.5, shadow: false }, ambient: { intensity: 0.55 } },
        axisLine: { lineStyle: { color: AXIS } },
        axisPointer: { lineStyle: { color: AXIS } },
        splitLine: { lineStyle: { color: GRID } },
      },
      series: [{ type: "bar3D", data, shading: "lambert", label: { show: false } }],
    });
    setTimeout(() => { try { chart.resize(); } catch (e) { /* noop */ } }, 60);
    return chart;
  }

  function resizeSoon(chart) {
    setTimeout(() => { try { chart.resize(); } catch (e) { /* noop */ } }, 60);
  }

  // Lazily fetch + register the world map for map3D (cached). Resolves false on failure.
  let _worldMapPromise = null;
  function ensureWorldMap() {
    if (_worldMapPromise) return _worldMapPromise;
    _worldMapPromise = fetch(WORLD_MAP_URL)
      .then((r) => (r.ok ? r.json() : null))
      .then((geo) => {
        if (geo && window.echarts && window.echarts.registerMap) {
          window.echarts.registerMap("world", geo);
          return true;
        }
        return false;
      })
      .catch(() => false);
    return _worldMapPromise;
  }

  function globeComponent() {
    return {
      baseColor: "#1c1b1d",
      baseTexture: EARTH_TEXTURE_URL, // optional; falls back to baseColor sphere if it 404s
      shading: "color",
      environment: "#0e0e10",
      atmosphere: { show: true },
      viewControl: { autoRotate: true, autoRotateSpeed: 6, distance: 200 },
    };
  }

  // -- Scatter GL (large-scale 2D scatter) --
  function plotScatterGL(el, rows, spec) {
    const { nums } = inferCols(rows);
    const xf = spec.x || nums[0];
    const yf = (spec.y && spec.y[0]) || nums[1];
    if (!xf || !yf || xf === yf) return null;
    const data = rows.map((r) => [toNum(r[xf]), toNum(r[yf])]).filter((p) => !isNaN(p[0]) && !isNaN(p[1]));
    if (!data.length) return null;
    const chart = window.echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      tooltip: { formatter: (p) => `${xf}: ${fmtNum(p.value[0])}<br/>${yf}: ${fmtNum(p.value[1])}` },
      xAxis: { name: xf, axisLabel: { color: AXIS }, nameTextStyle: { color: AXIS }, splitLine: { lineStyle: { color: GRID } } },
      yAxis: { name: yf, axisLabel: { color: AXIS }, nameTextStyle: { color: AXIS }, splitLine: { lineStyle: { color: GRID } } },
      series: [{ type: "scatterGL", data, symbolSize: 6, itemStyle: { color: color(0, 0.6) } }],
    });
    resizeSoon(chart);
    return chart;
  }

  // -- Polar bar (ECharts has no 3D polar bar; this is the closest: radial bars) --
  function plotPolarBar(el, rows, spec) {
    const { cols, nums, cats } = inferCols(rows);
    const xf = spec.x || cats[0] || cols[0];
    const vf = (spec.y && spec.y[0]) || nums[0];
    if (!xf || !vf) return null;
    const labels = rows.map((r) => String(r[xf] == null ? "" : r[xf]));
    const values = rows.map((r) => toNum(r[vf]));
    if (!labels.length) return null;
    const chart = window.echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      tooltip: {},
      angleAxis: { type: "category", data: labels, axisLabel: { color: AXIS } },
      radiusAxis: { axisLabel: { color: AXIS }, splitLine: { lineStyle: { color: GRID } } },
      polar: {},
      series: [{ type: "bar", data: values, coordinateSystem: "polar",
                 itemStyle: { color: color(0, 0.8) } }],
    });
    resizeSoon(chart);
    return chart;
  }

  // -- 3D Map (choropleth, extruded) --
  function plotMap3D(el, rows, spec) {
    const region = spec.x;
    const vf = spec.y && spec.y[0];
    if (!region || !vf) return null;
    const chart = window.echarts.init(el);
    ensureWorldMap().then((ok) => {
      if (!ok) {
        chart.setOption({
          backgroundColor: "transparent",
          graphic: { type: "text", left: "center", top: "middle",
                     style: { text: "World map unavailable (offline).", fill: AXIS } },
        });
        return;
      }
      const data = rows.map((r) => ({ name: String(r[region] == null ? "" : r[region]), value: toNum(r[vf]) }))
        .filter((d) => !isNaN(d.value));
      const vmax = Math.max(1, ...data.map((d) => d.value));
      chart.setOption({
        backgroundColor: "transparent",
        visualMap: { min: 0, max: vmax, calculable: true, inRange: { color: HEAT },
                     textStyle: { color: AXIS }, left: 4, bottom: 8 },
        series: [{
          type: "map3D", map: "world", regionHeight: 4, shading: "lambert",
          // Brighter base land + visible borders so regions read clearly on the dark UI.
          itemStyle: { color: "#5a5868", borderWidth: 0.8, borderColor: "rgba(255,255,255,0.45)" },
          emphasis: { itemStyle: { color: "#6d3bd7" },
                      label: { show: true, color: "#fff", fontSize: 12, fontWeight: "bold" } },
          // Name the regions that actually have data so the map is readable at a glance.
          label: { show: true, color: "#ffffff", fontSize: 11,
                   formatter: (p) => (p.value != null && !isNaN(p.value) ? p.name : "") },
          // Without explicit lights a lambert-shaded map renders almost black.
          light: {
            main: { intensity: 2.0, alpha: 50, beta: 35, shadow: false },
            ambient: { intensity: 0.8 },
          },
          postEffect: { enable: false },
          viewControl: { distance: 110, alpha: 50, beta: 0, autoRotate: false },
          data,
        }],
      });
    });
    resizeSoon(chart);
    return chart;
  }

  // -- 3D Graph (GL force-directed network) --
  function plotGraphGL(el, rows, spec) {
    const { cats } = inferCols(rows);
    const sf = spec.x || cats[0];
    const tf = spec.series || cats[1];
    if (!sf || !tf) return null;
    const nodeMap = new Map();
    const edges = [];
    rows.forEach((r) => {
      const s = String(r[sf] == null ? "" : r[sf]);
      const t = String(r[tf] == null ? "" : r[tf]);
      if (!s || !t) return;
      if (!nodeMap.has(s)) nodeMap.set(s, { id: s, name: s });
      if (!nodeMap.has(t)) nodeMap.set(t, { id: t, name: t });
      edges.push({ source: s, target: t });
    });
    const nodes = [...nodeMap.values()];
    if (!nodes.length || !edges.length) return null;
    // Scale node size down as the graph grows so it stays readable either way.
    const n = nodes.length;
    const symbolSize = n > 400 ? 5 : n > 150 ? 9 : n > 50 ? 14 : 20;
    const chart = window.echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      tooltip: { formatter: (p) => (p.dataType === "node" ? escapeH(p.data.name) : "") },
      series: [{
        type: "graphGL",
        nodes, edges,
        symbolSize,
        // Bright, opaque nodes + clearly visible edges (was nearly transparent before).
        itemStyle: { color: "#d0bcff", opacity: 1, borderColor: "#ffffff", borderWidth: 0.5 },
        lineStyle: { color: "rgba(173,198,255,0.55)", width: 1.4, opacity: 0.6 },
        label: { show: n <= 60, color: "#e5e1e4", position: "right", fontSize: 11 },
        // Stronger repulsion/gravity so nodes spread out instead of collapsing to the centre.
        forceAtlas2: {
          steps: 1,
          stopThreshold: 1,
          gravity: 0.8,
          scaling: 40,
          edgeWeight: [1, 4],
          jitterTolerence: 10,
          preventOverlap: true,
        },
      }],
    });
    resizeSoon(chart);
    return chart;
  }

  // Shared builder for globe point / bar charts.
  function _globePoints(rows, spec, valueField) {
    const lat = spec.lat, lon = spec.lon;
    if (!lat || !lon) return null;
    const data = rows.map((r) => {
      const la = toNum(r[lat]), lo = toNum(r[lon]);
      if (isNaN(la) || isNaN(lo)) return null;
      const val = valueField ? toNum(r[valueField]) : 1;
      return [lo, la, isNaN(val) ? 1 : val];
    }).filter(Boolean);
    return data.length ? data : null;
  }

  // -- Globe (3D Earth) with scatter points --
  function plotGlobe(el, rows, spec) {
    const data = _globePoints(rows, spec, spec.size);
    if (!data) return null;
    const chart = window.echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      globe: globeComponent(),
      series: [{ type: "scatter3D", coordinateSystem: "globe", data, symbolSize: 8,
                 itemStyle: { color: color(2), opacity: 0.9 } }],
    });
    resizeSoon(chart);
    return chart;
  }

  // -- 3D Bars on Globe --
  function plotBarGlobe(el, rows, spec) {
    const vf = spec.y && spec.y[0];
    const data = _globePoints(rows, spec, vf);
    if (!data) return null;
    const chart = window.echarts.init(el);
    const vmax = Math.max(1, ...data.map((d) => d[2]));
    chart.setOption({
      backgroundColor: "transparent",
      globe: globeComponent(),
      visualMap: { min: 0, max: vmax, dimension: 2, calculable: true, inRange: { color: HEAT },
                   textStyle: { color: AXIS }, right: 4, bottom: 8 },
      series: [{ type: "bar3D", coordinateSystem: "globe", data, barSize: 0.8,
                 shading: "lambert", minHeight: 0.3 }],
    });
    resizeSoon(chart);
    return chart;
  }

  // -- 3D Flight Lines on Globe --
  function plotLines3D(el, rows, spec) {
    const { lat, lon, lat2, lon2 } = spec;
    if (!lat || !lon || !lat2 || !lon2) return null;
    const data = rows.map((r) => {
      const la1 = toNum(r[lat]), lo1 = toNum(r[lon]), la2 = toNum(r[lat2]), lo2 = toNum(r[lon2]);
      if ([la1, lo1, la2, lo2].some(isNaN)) return null;
      return { coords: [[lo1, la1], [lo2, la2]] };
    }).filter(Boolean);
    if (!data.length) return null;
    const chart = window.echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      globe: globeComponent(),
      series: [{
        type: "lines3D", coordinateSystem: "globe",
        effect: { show: true, trailWidth: 2, trailLength: 0.2, trailOpacity: 0.6, period: 4 },
        lineStyle: { width: 1, color: color(2), opacity: 0.35 },
        data,
      }],
    });
    resizeSoon(chart);
    return chart;
  }

  // -- Flow field (GL vector field) --
  function plotFlowGL(el, rows, spec) {
    const { nums } = inferCols(rows);
    const xf = spec.x || nums[0];
    const yf = (spec.y && spec.y[0]) || nums[1];
    const uf = spec.u || nums[2];
    const vf = spec.v || nums[3];
    if (!xf || !yf || !uf || !vf) return null;
    const data = rows.map((r) => {
      const x = toNum(r[xf]), y = toNum(r[yf]), u = toNum(r[uf]), v = toNum(r[vf]);
      if ([x, y, u, v].some(isNaN)) return null;
      return [x, y, u, v, Math.sqrt(u * u + v * v)];
    }).filter(Boolean);
    if (!data.length) return null;
    const chart = window.echarts.init(el);
    const vmax = Math.max(1, ...data.map((d) => d[4]));
    chart.setOption({
      backgroundColor: "transparent",
      visualMap: { show: true, min: 0, max: vmax, dimension: 4, calculable: true,
                   inRange: { color: HEAT }, textStyle: { color: AXIS }, right: 4, bottom: 8 },
      xAxis: { axisLabel: { color: AXIS }, splitLine: { lineStyle: { color: GRID } } },
      yAxis: { axisLabel: { color: AXIS }, splitLine: { lineStyle: { color: GRID } } },
      series: [{ type: "flowGL", data, supersampling: 2, particleDensity: 128,
                 particleSize: 2, particleSpeed: 1, itemStyle: { opacity: 0.85 } }],
    });
    resizeSoon(chart);
    return chart;
  }

  // Dispatcher for all ECharts(-GL) types. Returns the chart instance or null.
  function drawEcharts(el, t, rows, spec) {
    switch (t) {
      case "bar3d": return plotBar3D(el, rows, spec);
      case "scattergl": return plotScatterGL(el, rows, spec);
      case "polarbar3d": return plotPolarBar(el, rows, spec);
      case "map3d": return plotMap3D(el, rows, spec);
      case "graphgl": return plotGraphGL(el, rows, spec);
      case "globe": return plotGlobe(el, rows, spec);
      case "bar3d_globe": return plotBarGlobe(el, rows, spec);
      case "lines3d": return plotLines3D(el, rows, spec);
      case "flowgl": return plotFlowGL(el, rows, spec);
      default: return null;
    }
  }

  // ------------------------------------------------------------- KPI cards
  function renderKpi(body, rows, spec) {
    const row = rows[0] || {};
    let cols = (spec.y && spec.y.length) ? spec.y : Object.keys(row).filter((k) => !isNaN(toNum(row[k])));
    if (!cols.length) cols = Object.keys(row);
    const grid = document.createElement("div");
    grid.className = "grid gap-3 " + (cols.length > 1 ? "grid-cols-2 md:grid-cols-3" : "grid-cols-1");
    cols.forEach((c) => {
      const card = document.createElement("div");
      card.className = "bg-surface-container-low/60 border border-primary/20 rounded-lg p-4";
      card.innerHTML =
        `<div class="text-label-xs font-label-xs text-on-surface-variant uppercase tracking-wide">${escapeH(c)}</div>` +
        `<div class="text-headline-md font-bold text-primary mt-1">${escapeH(fmtNum(row[c]))}</div>`;
      grid.appendChild(card);
    });
    body.appendChild(grid);
  }

  // ------------------------------------------------------------- draw one type
  // Returns a disposer function (or null) so the previous chart can be cleaned up.
  function drawType(body, rows, spec, t) {
    if (t === "table") { note(body, "Full result shown in the table below."); return null; }
    if (t === "kpi") { renderKpi(body, rows, spec); return function () { /* nothing to dispose */ }; }

    if (ECHARTS_TYPES.has(t)) {
      if (!window.echarts) { note(body, "Chart library (ECharts) not loaded."); return null; }
      const el = document.createElement("div");
      el.className = "bg-surface-container-low/40 border border-white/10 rounded-lg";
      el.style.height = "360px";
      el.style.width = "100%";
      body.appendChild(el);
      const chart = drawEcharts(el, t, rows, spec);
      if (!chart) { body.removeChild(el); note(body, `This result can't be shown as ${labelForType(t)}.`); return null; }
      return () => { try { chart.dispose(); } catch (e) { /* noop */ } };
    }

    if (PLOTLY_TYPES.has(t)) {
      if (!window.Plotly) { note(body, "3D library not loaded."); return null; }
      const el = document.createElement("div");
      el.className = "bg-surface-container-low/40 border border-white/10 rounded-lg";
      el.style.height = "360px";
      body.appendChild(el);
      const ok = t === "surface3d" ? plotSurface3D(el, rows, spec) : plotScatter3D(el, rows, spec);
      if (!ok) { body.removeChild(el); note(body, `This result can't be shown as ${labelForType(t)}.`); return null; }
      return () => { try { window.Plotly.purge(el); } catch (e) { /* noop */ } };
    }

    // Chart.js (2D)
    const config = buildChartJsConfig(t, rows, spec);
    if (!config) { note(body, `This result can't be shown as ${labelForType(t)}.`); return null; }
    const wrap = document.createElement("div");
    wrap.className = "bg-surface-container-low/40 border border-white/10 rounded-lg p-3";
    wrap.style.height = "340px";
    const canvas = document.createElement("canvas");
    wrap.appendChild(canvas);
    body.appendChild(wrap);
    const chart = new window.Chart(canvas, config);
    return () => { try { chart.destroy(); } catch (e) { /* noop */ } };
  }

  // ------------------------------------------------------------- public render
  // Returns true if a real chart/KPI was drawn (false for table/none/failure), so the
  // caller can decide whether to also show the raw data table.
  function render(container, rows, spec) {
    try {
      if (!container) return false;
      container.innerHTML = "";
      if (!spec || spec.type === "none" || !rows || !rows.length) return false;
      if (!window.Chart && !window.Plotly && !window.echarts) return false;

      // Apply the active palette (dashboard theme) for this render, default otherwise.
      CUR_PALETTE = (spec.palette && spec.palette.length) ? spec.palette : PALETTE;

      const wrap = document.createElement("div");
      wrap.className = "mt-2";
      container.appendChild(wrap);

      const toolbar = document.createElement("div");
      toolbar.className = "flex flex-wrap items-center gap-1 mb-2";
      wrap.appendChild(toolbar);

      const body = document.createElement("div");
      wrap.appendChild(body);

      // build the ordered, de-duped list of offered types (current type first).
      // In chart-only mode we drop "table" so the switcher never points at a hidden table.
      let offered = (spec.options && spec.options.length) ? spec.options.slice() : ["table"];
      if (spec.hide_table) offered = offered.filter((t) => t !== "table");
      let types = [...new Set([spec.type].concat(offered).filter(Boolean))];
      // Drop noisy gimmicks; keep curated 3D types only when the data actually suits them.
      types = types.filter((t) => {
        if (PERMA_HIDDEN.has(t)) return false;
        if (CURATED_3D.has(t)) return is3dSuitable(t, rows);
        return true;
      });
      // Proactively OFFER suitable 3D charts even if the backend didn't list them.
      CURATED_3D.forEach((t) => { if (!types.includes(t) && is3dSuitable(t, rows)) types.push(t); });
      if (!types.length) types = ["table"];

      // Default stays 2D (3D is opt-in) unless the backend explicitly chose a suitable 3D type.
      let active = spec.type;
      if (!types.includes(active)) {
        active = TYPE_PREFERENCE.find((t) => types.includes(t)) || types[0];
      }
      let dispose = null;
      let drewVisual = false;

      function draw(t) {
        active = t;
        [...toolbar.children].forEach((b) => { b.className = btnClass(b.dataset.type === t); });
        if (dispose) { try { dispose(); } catch (e) { /* noop */ } dispose = null; }
        body.innerHTML = "";
        try {
          dispose = drawType(body, rows, spec, t);
        } catch (e) {
          body.innerHTML = "";
          note(body, "Couldn't render this chart; showing the data instead.");
          dispose = null;
        }
        drewVisual = (t !== "table" && dispose !== null);
      }

      types.forEach((t) => {
        const btn = document.createElement("button");
        btn.dataset.type = t;
        btn.textContent = labelForType(t);
        btn.className = btnClass(t === active);
        btn.onclick = () => draw(t);
        toolbar.appendChild(btn);
      });

      draw(active);
      return drewVisual;
    } catch (e) {
      try { container.innerHTML = ""; } catch (_) { /* noop */ }
      return false;
    }
  }

  return { render: render, THEMES: THEMES };
})();
