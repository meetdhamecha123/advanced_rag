/**
 * TopBar — sticky header with sidebar toggle, breadcrumb, model badge, theme toggle.
 */

import {
  AppBar,
  Toolbar,
  IconButton,
  Chip,
  Tooltip,
  Box,
  Typography,
  useMediaQuery,
} from '@mui/material';
import {
  Menu as MenuIcon,
  LightMode,
  DarkMode,
  ChevronRight,
} from '@mui/icons-material';
import { useLocation, useNavigate } from 'react-router-dom';
import { useUIStore } from '@/stores/useUIStore';
import { useTheme, alpha } from '@mui/material/styles';

const ROUTE_MAP: Record<string, { label: string; parent?: string }> = {
  '/': { label: 'Dashboard' },
  '/chat': { label: 'Chat' },
  '/documents': { label: 'Documents' },
  '/settings': { label: 'Settings' },
};

export default function TopBar() {
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);
  const mode = useUIStore((s) => s.mode);
  const toggleMode = useUIStore((s) => s.toggleMode);
  const selectedDocIds = useUIStore((s) => s.selectedDocIds);
  const theme = useTheme();
  const isDark = mode === 'dark';
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const location = useLocation();
  const navigate = useNavigate();

  const pathSegments = location.pathname.split('/').filter(Boolean);
  const basePath = pathSegments.length ? `/${pathSegments[0]}` : '/';
  const routeInfo = ROUTE_MAP[basePath] ?? { label: 'Advanced RAG' };

  return (
    <AppBar
      position="sticky"
      elevation={0}
      sx={{
        bgcolor: isDark ? alpha('#060B14', 0.92) : alpha('#ffffff', 0.94),
        backdropFilter: 'blur(16px)',
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)'}`,
        zIndex: theme.zIndex.drawer - 1,
        '& .MuiToolbar-root': {
          minHeight: '44px !important',
          paddingTop: 0,
          paddingBottom: 0,
        },
      }}
    >
      <Toolbar disableGutters sx={{ px: 1.5, gap: 0.5 }}>
        {/* Sidebar toggle */}
        <Tooltip title="Toggle sidebar (Ctrl+B)">
          <IconButton
            onClick={toggleSidebar}
            size="small"
            sx={{
              color: theme.palette.text.disabled,
              width: 28, height: 28,
              '&:hover': { color: theme.palette.text.secondary, bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)' },
            }}
          >
            <MenuIcon sx={{ fontSize: 17 }} />
          </IconButton>
        </Tooltip>

        {/* Breadcrumb */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, ml: 0.5 }}>
          <Typography
            sx={{
              fontSize: '0.78rem',
              fontWeight: 500,
              color: theme.palette.text.disabled,
              cursor: 'pointer',
              '&:hover': { color: theme.palette.text.secondary },
            }}
            onClick={() => navigate('/')}
          >
            Advanced RAG
          </Typography>
          <ChevronRight sx={{ fontSize: 14, color: theme.palette.text.disabled }} />
          <Typography sx={{ fontSize: '0.78rem', fontWeight: 600, color: theme.palette.text.primary }}>
            {routeInfo.label}
          </Typography>
        </Box>

        <Box sx={{ flexGrow: 1 }} />

        {/* Active context badge */}
        {selectedDocIds.length > 0 && !isMobile && (
          <Tooltip title={`${selectedDocIds.length} document(s) in active context`}>
            <Box
              sx={{
                display: 'flex', alignItems: 'center', gap: 0.5,
                px: 1, py: 0.3, borderRadius: '5px',
                bgcolor: alpha(theme.palette.primary.main, isDark ? 0.12 : 0.08),
                border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`,
                cursor: 'default',
              }}
            >
              <Box
                sx={{
                  width: 5, height: 5, borderRadius: '50%',
                  bgcolor: theme.palette.primary.main,
                  animation: 'pulse 2s ease-in-out infinite',
                  '@keyframes pulse': {
                    '0%,100%': { opacity: 1 },
                    '50%': { opacity: 0.4 },
                  },
                }}
              />
              <Typography sx={{ fontSize: '0.68rem', fontWeight: 600, color: theme.palette.primary.main }}>
                {selectedDocIds.length} doc{selectedDocIds.length !== 1 ? 's' : ''} active
              </Typography>
            </Box>
          </Tooltip>
        )}

        {/* Model badge */}
        <Chip
          label="Gemini ✦"
          size="small"
          sx={{
            border: `1px solid ${alpha(theme.palette.primary.main, 0.25)}`,
            bgcolor: alpha(theme.palette.primary.main, 0.07),
            color: theme.palette.primary.main,
            fontWeight: 700,
            fontSize: '0.65rem',
            height: 20,
            '& .MuiChip-label': { px: 1 },
          }}
        />

        {/* Theme toggle pill */}
        <Tooltip title={isDark ? 'Light mode' : 'Dark mode'}>
          <Box
            onClick={toggleMode}
            role="button"
            aria-label="Toggle theme"
            sx={{
              display: 'flex', alignItems: 'center',
              width: 40, height: 20, borderRadius: '10px',
              bgcolor: isDark ? alpha(theme.palette.primary.main, 0.18) : alpha(theme.palette.primary.main, 0.08),
              border: `1px solid ${alpha(theme.palette.primary.main, 0.25)}`,
              cursor: 'pointer',
              transition: 'all 0.25s',
              position: 'relative', flexShrink: 0,
              '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.22) },
            }}
          >
            <Box
              sx={{
                position: 'absolute',
                left: isDark ? 20 : 1.5,
                width: 14, height: 14, borderRadius: '50%',
                bgcolor: theme.palette.primary.main,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                transition: 'left 0.25s cubic-bezier(0.4,0,0.2,1)',
                boxShadow: `0 1px 4px ${alpha(theme.palette.primary.main, 0.5)}`,
              }}
            >
              {isDark
                ? <DarkMode sx={{ fontSize: 8, color: '#fff' }} />
                : <LightMode sx={{ fontSize: 8, color: '#fff' }} />}
            </Box>
          </Box>
        </Tooltip>
      </Toolbar>
    </AppBar>
  );
}
