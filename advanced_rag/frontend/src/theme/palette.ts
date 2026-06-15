import type { PaletteMode } from '@mui/material';

/**
 * Enterprise / utilitarian palette.
 *
 * Design intent: read like a serious professional tool (GitHub / Atlassian /
 * IBM Carbon lineage), NOT a consumer AI app.
 *  - One restrained institutional blue as the only brand color
 *  - True neutral grays (no slate/violet tint)
 *  - Color is reserved for status and the single accent; everything else is neutral
 */

// Single institutional accent — a muted, serious blue (no indigo/violet).
const primary = {
  main: '#1A548A',  // institutional blue
  light: '#3A78B5',
  dark: '#103C66',
  contrastText: '#FFFFFF',
};

// Secondary is intentionally a quiet slate-gray, not a second bright hue.
const secondary = {
  main: '#5B6470',
  light: '#7C8593',
  dark: '#3E454F',
  contrastText: '#FFFFFF',
};

// Muted, non-neon status colors.
const status = {
  indexed: '#1E7A47',    // green
  processing: '#1A548A', // = accent blue
  pending: '#B26A00',    // amber
  failed: '#B42318',     // red
};

export const getPalette = (mode: PaletteMode) => ({
  mode,
  primary,
  secondary,
  status,

  ...(mode === 'dark'
    ? {
        // Neutral charcoal — deliberately NOT navy/slate-blue.
        background: {
          default: '#16181C',
          paper: '#1C1F24',
          sidebar: '#101216',
          card: '#1C1F24',
          elevated: '#23272E',
          hover: 'rgba(255, 255, 255, 0.05)',
        },
        text: {
          primary: '#E7E9EC',
          secondary: '#9AA1AB',
          disabled: '#646A73',
          muted: '#7B828C',
        },
        divider: 'rgba(255, 255, 255, 0.09)',
        border: {
          subtle: 'rgba(255, 255, 255, 0.09)',
          medium: 'rgba(255, 255, 255, 0.16)',
          strong: 'rgba(255, 255, 255, 0.28)',
        },
      }
    : {
        // Neutral gray canvas — no blue tint.
        background: {
          default: '#FFFFFF',
          paper: '#FFFFFF',
          sidebar: '#F4F5F6',
          card: '#FFFFFF',
          elevated: '#F0F1F3',
          hover: 'rgba(26, 84, 138, 0.06)',
        },
        text: {
          primary: '#1C1E21',
          secondary: '#5C6470',
          disabled: '#9AA1AB',
          muted: '#8A9099',
        },
        divider: '#E4E6E9',
        border: {
          subtle: '#E4E6E9',
          medium: '#D2D6DB',
          strong: '#B8BDC4',
        },
      }),
});

export type CustomPalette = ReturnType<typeof getPalette>;
