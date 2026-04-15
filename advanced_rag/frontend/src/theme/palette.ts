import type { PaletteMode } from '@mui/material';

// Common brand colors
const primary = {
  main: '#6366F1', // Indigo 500
  light: '#818CF8', // Indigo 400
  dark: '#4F46E5', // Indigo 600
  contrastText: '#FFFFFF',
};

const secondary = {
  main: '#0EA5E9', // Sky 500
  light: '#38BDF8', // Sky 400
  dark: '#0284C7', // Sky 600
  contrastText: '#FFFFFF',
};

const status = {
  indexed: '#10B981', // Emerald 500
  processing: '#3B82F6', // Blue 500
  pending: '#F59E0B', // Amber 500
  failed: '#EF4444', // Red 500
};

export const getPalette = (mode: PaletteMode) => ({
  mode,
  primary,
  secondary,
  status,
  
  ...(mode === 'dark'
    ? {
        background: {
          default: '#0F172A', // Lighter dark (Slate 900)
          paper: '#1E293B', // Lighter paper (Slate 800)
          sidebar: '#0B0F19', // Darker tone
          card: '#1E293B', // Elevated card background
          elevated: '#1F2937', // Hover/dropdown bg
          hover: 'rgba(99, 102, 241, 0.08)',
        },
        text: {
          primary: '#F8FAFC',
          secondary: '#94A3B8',
          disabled: '#475569',
          muted: '#64748B',
        },
        divider: 'rgba(255, 255, 255, 0.05)',
        border: {
          subtle: 'rgba(255, 255, 255, 0.05)',
          medium: 'rgba(255, 255, 255, 0.1)',
          strong: 'rgba(255, 255, 255, 0.2)',
        },
      }
    : {
        background: {
          default: '#FFFFFF', // Pure white
          paper: '#FFFFFF',
          sidebar: '#F1F5F9', // Slate 100
          card: '#FFFFFF',
          elevated: '#F1F5F9',
          hover: 'rgba(99, 102, 241, 0.05)',
        },
        text: {
          primary: '#1E293B', // Slate 800
          secondary: '#64748B', // Slate 500
          disabled: '#94A3B8',
          muted: '#94A3B8',
        },
        divider: 'rgba(15, 23, 42, 0.06)',
        border: {
          subtle: 'rgba(15, 23, 42, 0.06)',
          medium: 'rgba(15, 23, 42, 0.12)',
          strong: 'rgba(15, 23, 42, 0.2)',
        },
      }),
});

export type CustomPalette = ReturnType<typeof getPalette>;
