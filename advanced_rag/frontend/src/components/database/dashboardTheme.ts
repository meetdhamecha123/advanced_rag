/**
 * dashboardTheme — the shared "report canvas" colour system for the auto dashboard.
 *
 * Deliberately independent of the app's MUI theme so the dashboard can stay LIGHT and
 * colourful even when the app is in dark mode (a small ☀/☾ toggle flips just the dashboard).
 * Pure module (no React / echarts) so it can be imported statically without pulling the
 * heavy chart bundle into the main chunk.
 */

export type DashMode = 'light' | 'dark';

// ── Colour THEMES (user-pickable) ────────────────────────────────────────────────
// Each theme is a categorical palette (varied hues so series stay distinguishable —
// identity is always ALSO carried by labels/legend, never colour alone). "Vivid" is the
// CVD-validated default (six-checks pass, worst adjacent ΔE 22.5); the rest are curated
// "moods" that keep hue variety so adjacent series remain separable.
export interface DashTheme { id: string; name: string; palette: string[] }

export const DASH_THEMES: DashTheme[] = [
  { id: 'vivid',     name: 'Vivid',     palette: ['#6366F1', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6', '#EC4899', '#06B6D4', '#F97316', '#3B82F6', '#84CC16'] },
  { id: 'ocean',     name: 'Ocean',     palette: ['#0EA5E9', '#22D3EE', '#6366F1', '#14B8A6', '#3B82F6', '#0891B2', '#818CF8', '#0D9488', '#38BDF8', '#2563EB'] },
  { id: 'sunset',    name: 'Sunset',    palette: ['#F97316', '#EF4444', '#EC4899', '#F59E0B', '#DB2777', '#FB7185', '#8B5CF6', '#E11D48', '#FBBF24', '#F43F5E'] },
  { id: 'forest',    name: 'Forest',    palette: ['#16A34A', '#84CC16', '#0D9488', '#EAB308', '#22C55E', '#059669', '#65A30D', '#14B8A6', '#A3E635', '#4D7C0F'] },
  { id: 'grape',     name: 'Grape',     palette: ['#8B5CF6', '#EC4899', '#A855F7', '#6366F1', '#D946EF', '#7C3AED', '#F472B6', '#9333EA', '#E879F9', '#818CF8'] },
  { id: 'corporate', name: 'Corporate', palette: ['#2563EB', '#0EA5E9', '#64748B', '#0D9488', '#6366F1', '#0891B2', '#334155', '#3B82F6', '#94A3B8', '#475569'] },
  { id: 'contrast',  name: 'Contrast',  palette: ['#2563EB', '#F59E0B', '#10B981', '#EF4444', '#8B5CF6', '#EC4899', '#14B8A6', '#F97316', '#0EA5E9', '#84CC16'] },
];

export const DASH_THEME_IDS = DASH_THEMES.map((t) => t.id);

/** The palette for a theme id (falls back to the default "Vivid"). */
export function paletteFor(id?: string | null): string[] {
  return (DASH_THEMES.find((t) => t.id === id)?.palette) || DASH_THEMES[0].palette;
}

// Default categorical palette (the "Vivid" theme) — kept for callers that don't theme.
export const DASH_PALETTE = DASH_THEMES[0].palette;

// ── Report BACKGROUND themes (the printed-PDF "paper" look, user-pickable) ────────
// These style the whole exported report's chrome — page background, ink/heading colour,
// hairline rules, muted sub-text — INDEPENDENTLY of the categorical chart palette above.
// So any paper (Ivory / Midnight Navy / …) pairs with any chart palette (Vivid / Ocean / …).
// `dark: true` themes flip the panel charts to their dark-axis variant so labels stay legible.
export interface ReportTheme {
  id: string;
  name: string;
  dark: boolean;
  paper: string;    // page / section background
  ink: string;      // headings + heavy heading rules
  sub: string;      // muted sub-text
  hair: string;     // hairlines + table borders
}

export const REPORT_THEMES: ReportTheme[] = [
  // Light papers
  { id: 'ivory',     name: 'Ivory Classic',   dark: false, paper: '#F7F5EF', ink: '#141210', sub: '#6B6154', hair: '#D9D3C6' },
  { id: 'arctic',    name: 'Arctic White',    dark: false, paper: '#FFFFFF', ink: '#0F172A', sub: '#64748B', hair: '#E4E9F2' },
  { id: 'sepia',     name: 'Sepia Ledger',    dark: false, paper: '#F3E8D3', ink: '#3E2E1B', sub: '#8A6D48', hair: '#DAC5A0' },
  { id: 'blueprint', name: 'Blueprint',       dark: false, paper: '#E9F0F7', ink: '#173A5A', sub: '#587291', hair: '#C2D4E5' },
  { id: 'mint',      name: 'Mint Report',     dark: false, paper: '#EDF6F0', ink: '#13352A', sub: '#5A7A6B', hair: '#C9E1D3' },
  { id: 'rose',      name: 'Rose Quartz',     dark: false, paper: '#FBEFF1', ink: '#4A2530', sub: '#8C6A72', hair: '#EBD1D7' },
  // Dark / executive
  { id: 'slate',     name: 'Slate Executive', dark: true,  paper: '#23272E', ink: '#F1F3F5', sub: '#AEB6BF', hair: '#3B424B' },
  { id: 'midnight',  name: 'Midnight Navy',   dark: true,  paper: '#111F38', ink: '#F5F1E4', sub: '#A7B3C8', hair: '#2A3B58' },
  { id: 'obsidian',  name: 'Obsidian',        dark: true,  paper: '#0B0E14', ink: '#E6EDF3', sub: '#8B97A6', hair: '#232B36' },
];

export const REPORT_THEME_IDS = REPORT_THEMES.map((t) => t.id);

/** The report theme for an id (falls back to "Ivory Classic"). */
export function reportThemeFor(id?: string | null): ReportTheme {
  return REPORT_THEMES.find((t) => t.id === id) || REPORT_THEMES[0];
}

export const REPORT_THEME_DEFAULT = REPORT_THEMES[0];

export interface Colors {
  page: string; card: string; cardHeader: string;
  ink: string; sub: string; muted: string;
  border: string; grid: string; axis: string;
}

export function colorsFor(dark: boolean): Colors {
  return dark
    ? {
        page: '#0D1117', card: '#161B22', cardHeader: 'rgba(255,255,255,0.02)',
        ink: '#E6EDF3', sub: '#9AA7B4', muted: '#6E7B8A',
        border: 'rgba(255,255,255,0.09)', grid: 'rgba(255,255,255,0.10)', axis: 'rgba(255,255,255,0.80)',
      }
    : {
        page: '#F3F6FC', card: '#FFFFFF', cardHeader: '#FBFCFE',
        ink: '#0F172A', sub: '#5B6676', muted: '#94A0B0',
        border: '#E4E9F2', grid: 'rgba(15,23,42,0.07)', axis: 'rgba(15,23,42,0.66)',
      };
}
