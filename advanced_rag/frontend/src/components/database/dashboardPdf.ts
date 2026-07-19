/**
 * dashboardToPdf — capture a rendered dashboard to a polished, premium PDF Blob, client-side.
 *
 * The off-screen report (FullDashboard's light copy) is laid out as:
 *   • a full-bleed gradient COVER card (`data-pdf-cover`) at the top of page 1, then
 *   • one card per analytics panel (`data-pdf-section`), each rasterised with html2canvas
 *     at high DPI and paginated onto portrait A4 under a slim running header and above a
 *     page-numbered footer, on a soft page background so the white cards read as cards.
 *
 * Reuses the EXACT charts + data tables the user sees (pixel-perfect) rather than
 * re-rendering server-side. Uploaded to Slack via send-pdf, or downloaded directly.
 */
import { jsPDF } from 'jspdf';
import html2canvas from 'html2canvas';
import { REPORT_THEME_DEFAULT, type ReportTheme } from './dashboardTheme';

// #rrggbb → [r,g,b] for jsPDF's numeric colour setters.
function rgb(hex: string): [number, number, number] {
  const h = hex.replace('#', '');
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

// The report's page chrome (background / ink / hairlines) is driven by the chosen report
// THEME so the PDF paper matches the off-screen report exactly (Ivory / Midnight Navy / …).
export async function dashboardToPdf(root: HTMLElement, title: string, theme: ReportTheme = REPORT_THEME_DEFAULT): Promise<Blob> {
  const INK = rgb(theme.ink);
  const SUB = rgb(theme.sub);
  const PAGE_BG_HEX = theme.paper;
  const PAGE_BG = rgb(theme.paper);
  const HAIRLINE = rgb(theme.hair);
  const pdf = new jsPDF({ orientation: 'portrait', unit: 'pt', format: 'a4' });
  const pageW = pdf.internal.pageSize.getWidth();
  const pageH = pdf.internal.pageSize.getHeight();
  const margin = 34;
  const headerH = 30;   // continuation-page running header
  const footerH = 26;
  const heading = title || 'Database Dashboard';
  let page = 1;

  const paintBg = () => { pdf.setFillColor(...PAGE_BG); pdf.rect(0, 0, pageW, pageH, 'F'); };

  const drawRunningHeader = () => {
    pdf.setFillColor(...INK);
    pdf.rect(0, 0, pageW, 3, 'F');                       // thin near-black top rule
    pdf.setFont('times', 'bold');
    pdf.setFontSize(9);
    pdf.setTextColor(...INK);
    pdf.text(heading.toUpperCase(), margin, 20);
  };

  const drawFooter = () => {
    pdf.setDrawColor(...HAIRLINE);
    pdf.setLineWidth(0.5);
    pdf.line(margin, pageH - footerH + 4, pageW - margin, pageH - footerH + 4);
    pdf.setFontSize(8);
    pdf.setTextColor(...SUB);
    pdf.setFont('times', 'italic');
    pdf.text('Synapse · Verified Analytics Report', margin, pageH - 11);
    pdf.setFont('times', 'normal');
    pdf.text(`Page ${page}`, pageW - margin, pageH - 11, { align: 'right' });
  };

  const shoot = (el: HTMLElement, scale = 2.4) =>
    html2canvas(el, { backgroundColor: PAGE_BG_HEX, scale, useCORS: true, logging: false });

  const cover = root.querySelector<HTMLElement>('[data-pdf-cover]');
  const sections = Array.from(root.querySelectorAll<HTMLElement>('[data-pdf-section]'));
  const targets = sections.length ? sections : [root];

  const usableBottom = pageH - footerH - 4;
  const maxImgH = usableBottom - (margin + headerH); // usable height for one image mid-document

  paintBg();
  let y = margin;

  // ── Page-1 cover (branded gradient card) ──────────────────────────────────
  if (cover) {
    const cv = await shoot(cover, 2.7);
    const w = pageW - margin * 2;
    const h = (cv.height / cv.width) * w;
    pdf.addImage(cv.toDataURL('image/png'), 'PNG', margin, y, w, h);
    y += h + 18;
  } else {
    drawRunningHeader();
    y = margin + 10;
    pdf.setFont('times', 'bold');
    pdf.setFontSize(20);
    pdf.setTextColor(...INK);
    pdf.text(heading.toUpperCase(), margin, y);
    y += 14;
    pdf.setFont('times', 'italic');
    pdf.setFontSize(9);
    pdf.setTextColor(...SUB);
    pdf.text(`Generated ${new Date().toLocaleString()}`, margin, y + 6);
    y += 20;
  }

  // ── Panel cards ───────────────────────────────────────────────────────────
  for (const sec of targets) {
    const canvas = await shoot(sec, 2.4);
    let w = pageW - margin * 2;
    let h = (canvas.height / canvas.width) * w;
    if (h > maxImgH) { const s = maxImgH / h; h *= s; w *= s; }

    // Page break if it won't fit (unless we're already at the top of a page).
    if (y + h > usableBottom && y > margin + 40) {
      drawFooter();
      pdf.addPage();
      page += 1;
      paintBg();
      drawRunningHeader();
      y = margin + headerH;
    }
    const x = (pageW - w) / 2;
    pdf.addImage(canvas.toDataURL('image/png'), 'PNG', x, y, w, h);
    y += h + 16;
  }

  drawFooter();
  return pdf.output('blob');
}
