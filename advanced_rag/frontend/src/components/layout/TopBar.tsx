/**
 * TopBar — compact 34px header with breadcrumb, search trigger, and model badge.
 */

import {
  AppBar,
  Toolbar,
  Chip,
  Tooltip,
  Box,
  Typography,
  useMediaQuery,
} from '@mui/material';
import {
  ChevronRight,
  SearchRounded,
} from '@mui/icons-material';
import { useLocation, useNavigate } from 'react-router-dom';
import { useUIStore } from '@/stores/useUIStore';
import { useTheme, alpha } from '@mui/material/styles';

const ROUTE_MAP: Record<string, { label: string }> = {
  '/': { label: 'Workspace' },
  '/dashboard': { label: 'Dashboard' },
  '/chat': { label: 'Chat' },
  '/documents': { label: 'Documents' },
  '/settings': { label: 'Settings' },
  '/viewer': { label: 'Viewer' },
};

export default function TopBar() {
  const mode = useUIStore((s) => s.mode);
  const selectedDocIds = useUIStore((s) => s.selectedDocIds);
  const theme = useTheme();
  const isDark = mode === 'dark';
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const location = useLocation();
  const navigate = useNavigate();

  const pathSegments = location.pathname.split('/').filter(Boolean);
  const basePath = pathSegments.length ? `/${pathSegments[0]}` : '/';
  const routeInfo = ROUTE_MAP[basePath] ?? { label: 'Advanced RAG' };

  const borderCol = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  return (
    <AppBar
      position="sticky"
      elevation={0}
      sx={{
        bgcolor: isDark ? alpha('#0D1117', 0.95) : alpha('#ffffff', 0.96),
        backdropFilter: 'blur(16px)',
        borderBottom: `1px solid ${borderCol}`,
        zIndex: theme.zIndex.appBar,
        '& .MuiToolbar-root': {
          minHeight: '34px !important',
          paddingTop: 0,
          paddingBottom: 0,
        },
      }}
    >
      <Toolbar disableGutters sx={{ px: 1.5, gap: 0.75 }}>
        {/* Breadcrumb */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <Typography
            sx={{
              fontSize: '0.72rem', fontWeight: 500,
              color: theme.palette.text.disabled,
              cursor: 'pointer',
              '&:hover': { color: theme.palette.text.secondary },
              transition: 'color 0.12s',
            }}
            onClick={() => navigate('/')}
          >
            Advanced RAG
          </Typography>
          <ChevronRight sx={{ fontSize: 13, color: theme.palette.text.disabled }} />
          <Typography sx={{ fontSize: '0.72rem', fontWeight: 600, color: theme.palette.text.primary }}>
            {routeInfo.label}
          </Typography>
        </Box>

        {/* ── Search trigger (navigates to chat) ── */}
        {!isMobile && (
          <Tooltip title="Search documents (Ctrl+K)" placement="bottom">
            <Box
              onClick={() => navigate('/chat')}
              sx={{
                display: 'flex', alignItems: 'center', gap: 0.75,
                ml: 2, px: 1.5, py: 0.35,
                borderRadius: '6px', cursor: 'pointer',
                bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
                border: `1px solid ${borderCol}`,
                transition: 'all 0.15s',
                '&:hover': {
                  bgcolor: isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.05)',
                  borderColor: alpha(theme.palette.primary.main, 0.3),
                },
                minWidth: 180,
              }}
            >
              <SearchRounded sx={{ fontSize: 14, color: theme.palette.text.disabled }} />
              <Typography sx={{ fontSize: '0.68rem', color: theme.palette.text.disabled, flex: 1 }}>
                Ask your documents…
              </Typography>
              <Box
                sx={{
                  px: 0.6, py: 0.1, borderRadius: '3px',
                  bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)',
                  fontSize: '0.58rem', fontWeight: 600,
                  color: theme.palette.text.disabled,
                  fontFamily: 'monospace',
                }}
              >
                Ctrl+K
              </Box>
            </Box>
          </Tooltip>
        )}

        <Box sx={{ flexGrow: 1 }} />

        {/* Active context badge */}
        {selectedDocIds.length > 0 && !isMobile && (
          <Tooltip title={`${selectedDocIds.length} document(s) in active context`}>
            <Box
              sx={{
                display: 'flex', alignItems: 'center', gap: 0.5,
                px: 0.8, py: 0.2, borderRadius: '4px',
                bgcolor: alpha(theme.palette.primary.main, isDark ? 0.10 : 0.06),
                border: `1px solid ${alpha(theme.palette.primary.main, 0.15)}`,
                cursor: 'default',
              }}
            >
              <Box
                sx={{
                  width: 5, height: 5, borderRadius: '50%',
                  bgcolor: theme.palette.primary.main,
                  animation: 'pulse 2s ease-in-out infinite',
                  '@keyframes pulse': { '0%,100%': { opacity: 1 }, '50%': { opacity: 0.4 } },
                }}
              />
              <Typography sx={{ fontSize: '0.62rem', fontWeight: 600, color: theme.palette.primary.main }}>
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
            border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`,
            bgcolor: alpha(theme.palette.primary.main, 0.06),
            color: theme.palette.primary.main,
            fontWeight: 700, fontSize: '0.6rem', height: 18,
            '& .MuiChip-label': { px: 0.8 },
          }}
        />
      </Toolbar>
    </AppBar>
  );
}
