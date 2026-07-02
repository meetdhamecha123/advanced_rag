/**
 * exportData - client-side download helpers for result cards.
 *
 *  - downloadCsv       : turn columns + rows into a UTF-8 CSV (opens in Excel).
 *  - downloadChartPng  : grab the rendered chart <canvas> and save it as a PNG.
 *
 * No dependencies: CSV is built by hand; PNG uses the canvas Chart.js/ECharts
 * already render to. Both trigger a normal browser download.
 */

// UTF-8 byte-order mark; prepended to CSV so Excel detects the encoding.
const BOM = String.fromCharCode(0xfeff);

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Sanitize an arbitrary string (e.g. the question) into a safe file base name. */
export function safeFileName(base: string, fallback = 'result'): string {
  const s = (base || '')
    .replace(/\s+/g, '_')
    .replace(/[^A-Za-z0-9_-]/g, '')
    .slice(0, 48);
  return s || fallback;
}

/** Build a CSV from columns + rows and download it. */
export function downloadCsv(columns: string[], rows: unknown[][], filename = 'data.csv'): void {
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? '' : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const head = columns.map(esc).join(',');
  const body = rows.map((r) => r.map(esc).join(',')).join('\r\n');
  const csv = `${head}\r\n${body}`;
  triggerDownload(new Blob([BOM, csv], { type: 'text/csv;charset=utf-8;' }), filename);
}

/**
 * Find the chart <canvas> inside `container` and download it as a PNG. Composites
 * onto `bg` first so light-on-dark chart text stays readable (a transparent export
 * would render axis labels invisible on a white viewer). Returns false if no canvas.
 */
export function downloadChartPng(
  container: HTMLElement | null,
  filename = 'chart.png',
  bg = '#ffffff',
): boolean {
  const canvas = container?.querySelector('canvas') as HTMLCanvasElement | null;
  if (!canvas) return false;
  const out = document.createElement('canvas');
  out.width = canvas.width || canvas.clientWidth;
  out.height = canvas.height || canvas.clientHeight;
  const ctx = out.getContext('2d');
  if (!ctx) return false;
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, out.width, out.height);
  ctx.drawImage(canvas, 0, 0);
  out.toBlob((blob) => { if (blob) triggerDownload(blob, filename); }, 'image/png');
  return true;
}
