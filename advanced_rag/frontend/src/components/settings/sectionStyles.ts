import { alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';

/**
 * Shared card + section-header styling for the Settings page modules, so every
 * section (built-in and the Task-7 additions) looks identical to the originals.
 */
export function useSectionStyles() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const cardSx = {
    border: `1px solid ${theme.palette.divider}`,
    bgcolor: isDark ? alpha(theme.palette.background.paper, 0.6) : '#fff',
    boxShadow: isDark ? 'none' : '0 1px 3px rgba(0,0,0,0.06)',
    borderRadius: '8px',
  } as const;

  const sectionHeaderSx = {
    fontWeight: 700,
    fontSize: '0.92rem',
    mb: 2,
    pb: 1.25,
    borderBottom: `1px solid ${theme.palette.divider}`,
    display: 'flex',
    alignItems: 'center',
    gap: 1,
  } as const;

  return { theme, isDark, cardSx, sectionHeaderSx };
}
