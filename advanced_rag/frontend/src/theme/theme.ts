import { createTheme, alpha, type PaletteMode } from '@mui/material/styles';
import { getPalette } from './palette';

export const getAppTheme = (mode: PaletteMode) => {
  const palette = getPalette(mode);
  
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
      fontFamily: '"Inter", "Roboto", "Helvetica", "Arial", sans-serif',
      h4: { fontWeight: 800, letterSpacing: '-0.03em' },
      h5: { fontWeight: 800, letterSpacing: '-0.02em' },
      h6: { fontWeight: 700, letterSpacing: '-0.01em' },
      subtitle1: { fontWeight: 600, color: palette.text.secondary },
      body2: { color: palette.text.secondary },
      button: { textTransform: 'none', fontWeight: 600, letterSpacing: '0.01em' },
    },

    shape: { borderRadius: 16 },

    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            scrollbarColor: `${alpha(palette.primary.main, 0.3)} transparent`,
            '&::-webkit-scrollbar': { width: 6, height: 6 },
            '&::-webkit-scrollbar-track': { background: 'transparent' },
            '&::-webkit-scrollbar-thumb': {
              background: alpha(palette.primary.main, 0.3),
              borderRadius: 3,
            },
            '&::-webkit-scrollbar-thumb:hover': {
              background: alpha(palette.primary.main, 0.5),
            },
          },
        },
      },

      MuiButton: {
        styleOverrides: {
          root: {
            borderRadius: 12,
            padding: '8px 20px',
            transition: 'all 0.2s cubic-bezier(0.4, 0, 0.2, 1)',
          },
          contained: {
            boxShadow: `0 4px 14px 0 ${alpha(palette.primary.main, 0.39)}`,
            '&:hover': { 
              boxShadow: `0 6px 20px 0 ${alpha(palette.primary.main, 0.5)}`,
              transform: 'translateY(-1px)'
            },
          },
          outlined: {
            borderWidth: '1.5px',
            borderColor: palette.border.medium,
            '&:hover': {
              borderWidth: '1.5px',
              backgroundColor: palette.background.hover,
            }
          }
        },
      },

      MuiPaper: {
        styleOverrides: {
          root: {
            backgroundImage: 'none',
            border: `1px solid ${palette.border.subtle}`,
            boxShadow: mode === 'dark' 
              ? '0 4px 24px -4px rgba(0, 0, 0, 0.3)' 
              : '0 4px 24px -4px rgba(15, 23, 42, 0.08)',
          },
        },
      },

      MuiCard: {
        styleOverrides: {
          root: {
            background: palette.background.card,
            border: `1px solid ${palette.border.subtle}`,
            borderRadius: 20,
            boxShadow: mode === 'dark' 
              ? '0 8px 32px -4px rgba(0, 0, 0, 0.3)' 
              : '0 10px 40px -10px rgba(15, 23, 42, 0.08)',
            transition: 'box-shadow 0.3s ease',
            '&:hover': {
              boxShadow: mode === 'dark'
                ? '0 12px 48px -4px rgba(0, 0, 0, 0.4)'
                : '0 12px 48px -10px rgba(15, 23, 42, 0.12)',
            }
          },
        },
      },

      MuiChip: {
        styleOverrides: {
          root: { 
            fontWeight: 600, 
            fontSize: '0.75rem',
            borderRadius: 8,
          },
          outlined: {
            borderWidth: '1.5px',
            borderColor: palette.border.medium,
          }
        },
      },

      MuiTextField: {
        styleOverrides: {
          root: {
            '& .MuiOutlinedInput-root': {
              borderRadius: 12,
              backgroundColor: mode === 'dark' ? 'rgba(0,0,0,0.2)' : 'rgba(255,255,255,0.8)',
              transition: 'all 0.2s',
              '& fieldset': { 
                borderWidth: '1.5px',
                borderColor: palette.border.medium 
              },
              '&:hover fieldset': { 
                borderColor: palette.primary.light 
              },
              '&.Mui-focused': {
                backgroundColor: palette.background.card,
                boxShadow: `0 0 0 4px ${alpha(palette.primary.main, 0.15)}`,
              },
              '&.Mui-focused fieldset': {
                borderWidth: '1.5px',
              }
            },
          },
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

      MuiListItemButton: {
        styleOverrides: {
          root: {
            borderRadius: 12,
            margin: '2px 12px',
            padding: '8px 16px',
            transition: 'all 0.2s',
            position: 'relative',
            '&:hover': { 
              backgroundColor: palette.background.hover 
            },
            '&.Mui-selected': {
              backgroundColor: alpha(palette.primary.main, mode === 'dark' ? 0.15 : 0.08),
              color: palette.primary.main,
              '&:hover': { backgroundColor: alpha(palette.primary.main, mode === 'dark' ? 0.2 : 0.12) },
              '&::before': {
                content: '""',
                position: 'absolute',
                left: -8, // Offset because of margin
                top: '50%',
                transform: 'translateY(-50%)',
                height: '60%',
                width: 4,
                borderRadius: '0 4px 4px 0',
                backgroundColor: palette.primary.main,
              }
            },
          },
        },
      },
    },
  });
};
