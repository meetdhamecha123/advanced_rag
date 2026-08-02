/**
 * TopBar — compact 34px header with breadcrumb, search trigger, and model badge.
 */

import SynapseLogo from '@/components/common/SynapseLogo';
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
  '/documents': { label: 'Documents' },
  '/settings': { label: 'Settings' },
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
  const routeInfo = ROUTE_MAP[basePath] ?? { label: 'Synapse' };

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
          <Box
            onClick={() => navigate('/')}
            sx={{
              display: 'flex', alignItems: 'center', gap: 0.6,
              cursor: 'pointer', color: theme.palette.text.secondary,
              '&:hover': { color: theme.palette.primary.main },
              transition: 'color 0.12s',
            }}
          >
            <SynapseLogo size={15} title={null} />
            <Typography sx={{ fontSize: '0.74rem', fontWeight: 600, letterSpacing: '0.01em' }}>
              Synapse
            </Typography>
          </Box>
          <ChevronRight sx={{ fontSize: 13, color: theme.palette.text.disabled }} />
          <Typography sx={{ fontSize: '0.72rem', fontWeight: 600, color: theme.palette.text.primary }}>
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

      </Toolbar>
    </AppBar>
  );
}
