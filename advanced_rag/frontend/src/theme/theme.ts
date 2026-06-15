import { createTheme, alpha, type PaletteMode } from '@mui/material/styles';
import { getPalette } from './palette';

/**
 * Enterprise / utilitarian theme.
 *
 * Principles:
 *  - Tight radii (4px) — no pill/rounded-everything look
 *  - Hairline 1px borders define structure; shadows are minimal/absent
 *  - Flat buttons (no colored glow, no hover lift)
 *  - Restrained focus ring instead of a 4px halo
 *  - Normal heading weights (600), no negative letter-spacing
 *  - Denser controls and list rows
 */
export const getAppTheme = (mode: PaletteMode) => {
  const palette = getPalette(mode);
  const isDark = mode === 'dark';

  return createTheme({
    palette: {
      mode,
      primary: palette.primary,
      secondary: palette.secondary,
      background: {
        default: palette.background.default,
        paper: palette.background.paper,
      },
      text: {
        primary: palette.text.primary,
        secondary: palette.text.secondary,
        disabled: palette.text.disabled,
      },
      divider: palette.divider,
      error: { main: palette.status.failed },
      warning: { main: palette.status.pending },
      info: { main: palette.status.processing },
      success: { main: palette.status.indexed },
    },

    typography: {
      fontFamily:
        '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
      // Restrained, professional hierarchy — no 800 weights, no negative tracking.
      h4: { fontWeight: 600, fontSize: '1.5rem', letterSpacing: 0 },
      h5: { fontWeight: 600, fontSize: '1.25rem', letterSpacing: 0 },
      h6: { fontWeight: 600, fontSize: '1.05rem', letterSpacing: 0 },
      subtitle1: { fontWeight: 600, color: palette.text.secondary },
      subtitle2: { fontWeight: 600, color: palette.text.secondary },
      body1: { fontSize: '0.9rem' },
      body2: { fontSize: '0.825rem', color: palette.text.secondary },
      button: { textTransform: 'none', fontWeight: 500, letterSpacing: 0 },
      caption: { fontSize: '0.75rem' },
    },

    // Tight, consistent corner radius.
    shape: { borderRadius: 4 },

    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            scrollbarColor: `${palette.border.strong} transparent`,
            '&::-webkit-scrollbar': { width: 10, height: 10 },
            '&::-webkit-scrollbar-track': { background: 'transparent' },
            '&::-webkit-scrollbar-thumb': {
              background: palette.border.strong,
              borderRadius: 0,
              border: `2px solid ${palette.background.default}`,
            },
            '&::-webkit-scrollbar-thumb:hover': {
              background: palette.text.disabled,
            },
          },
        },
      },

      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: {
          root: {
            borderRadius: 4,
            padding: '5px 14px',
            fontSize: '0.825rem',
            minHeight: 32,
            transition: 'background-color 0.12s ease, border-color 0.12s ease',
          },
          // Flat — no colored glow, no translate-on-hover.
          contained: {
            boxShadow: 'none',
            '&:hover': { boxShadow: 'none', backgroundColor: palette.primary.dark },
          },
          outlined: {
            borderColor: palette.border.medium,
            color: palette.text.primary,
            '&:hover': {
              borderColor: palette.border.strong,
              backgroundColor: palette.background.hover,
            },
          },
          text: {
            '&:hover': { backgroundColor: palette.background.hover },
          },
        },
      },

      MuiIconButton: {
        styleOverrides: {
          root: { borderRadius: 4 },
        },
      },

      // Paper = structural surface defined by a hairline border, no float.
      MuiPaper: {
        styleOverrides: {
          root: {
            backgroundImage: 'none',
            border: `1px solid ${palette.border.subtle}`,
            boxShadow: 'none',
          },
        },
      },

      MuiCard: {
        defaultProps: { elevation: 0 },
        styleOverrides: {
          root: {
            background: palette.background.card,
            border: `1px solid ${palette.border.subtle}`,
            borderRadius: 6,
            boxShadow: 'none',
            transition: 'border-color 0.12s ease',
            '&:hover': { borderColor: palette.border.medium },
          },
        },
      },

      MuiChip: {
        styleOverrides: {
          root: {
            fontWeight: 500,
            fontSize: '0.72rem',
            height: 22,
            borderRadius: 4,
          },
          outlined: { borderColor: palette.border.medium },
        },
      },

      MuiTextField: {
        defaultProps: { size: 'small' },
        styleOverrides: {
          root: {
            '& .MuiOutlinedInput-root': {
              borderRadius: 4,
              backgroundColor: palette.background.default,
              transition: 'border-color 0.12s ease, box-shadow 0.12s ease',
              '& fieldset': { borderColor: palette.border.medium },
              '&:hover fieldset': { borderColor: palette.border.strong },
              '&.Mui-focused': {
                // Restrained 1px ring, not a 4px halo.
                boxShadow: `0 0 0 1px ${palette.primary.main}`,
              },
              '&.Mui-focused fieldset': {
                borderColor: palette.primary.main,
                borderWidth: '1px',
              },
            },
          },
        },
      },

      MuiOutlinedInput: {
        styleOverrides: {
          root: { borderRadius: 4 },
        },
      },

      MuiDrawer: {
        styleOverrides: {
          paper: {
            background: palette.background.sidebar,
            borderRight: `1px solid ${palette.border.subtle}`,
          },
        },
      },

      MuiTooltip: {
        styleOverrides: {
          tooltip: {
            backgroundColor: isDark ? '#2B2F36' : '#23262B',
            fontSize: '0.72rem',
            fontWeight: 500,
            borderRadius: 4,
            padding: '4px 8px',
          },
        },
      },

      MuiListItemButton: {
        styleOverrides: {
          root: {
            borderRadius: 4,
            margin: '1px 8px',
            padding: '5px 10px',
            transition: 'background-color 0.12s ease',
            position: 'relative',
            '&:hover': { backgroundColor: palette.background.hover },
            '&.Mui-selected': {
              backgroundColor: alpha(palette.primary.main, isDark ? 0.18 : 0.10),
              color: palette.primary.main,
              '&:hover': {
                backgroundColor: alpha(palette.primary.main, isDark ? 0.24 : 0.14),
              },
              '&::before': {
                content: '""',
                position: 'absolute',
                left: -8,
                top: 0,
                height: '100%',
                width: 2,
                backgroundColor: palette.primary.main,
              },
            },
          },
        },
      },
    },
  });
};
