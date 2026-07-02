/**
 * ActivityBar — VS Code-style 48px vertical icon rail.
 *
 * Uses justifyContent:'space-between' with two groups:
 *   TOP  → Logo + divider + 4 nav icons
 *   BOTTOM → Settings + Theme
 */

import { Box, Tooltip, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  GridViewRounded as DashboardIcon,
  ChatBubbleOutlineRounded as ChatIcon,
  DescriptionOutlined as DocsIcon,
  FolderOpenRounded as ViewerIcon,
  SettingsOutlined as SettingsIcon,
  AutoAwesome as LogoIcon,
  WorkspacesRounded as WorkspaceIcon,
  MonitorHeartRounded as MonitorIcon,
  StorageRounded as DatabaseIcon,
  ExtensionRounded as IntegrationsIcon,
  AutoAwesomeRounded as AgentIcon,
  DarkMode,
  LightMode,
} from '@mui/icons-material';
import { useNavigate, useLocation } from 'react-router-dom';
import { useEffect } from 'react';
import { useUIStore, type PanelId } from '@/stores/useUIStore';
import { prefetchRoute, prefetchAllRoutesWhenIdle } from '@/routes/lazyRoutes';

const ACTIVITY_BAR_WIDTH = 48;

interface NavItem {
  id: string;
  path: string;
  label: string;
  icon: React.ElementType;
  panelId: PanelId;
}

const NAV_ITEMS: NavItem[] = [
  { id: 'workspace',    path: '/',              label: 'Workspace',        icon: WorkspaceIcon,    panelId: null },
  { id: 'dashboard',    path: '/dashboard',     label: 'Dashboard',        icon: DashboardIcon,    panelId: null },
  { id: 'chat',         path: '/chat',          label: 'Chat',             icon: ChatIcon,         panelId: 'chat' },
  { id: 'documents',    path: '/documents',     label: 'Documents',        icon: DocsIcon,         panelId: null },
  { id: 'viewer',       path: '/viewer',        label: 'Viewer',           icon: ViewerIcon,       panelId: null },
  { id: 'monitoring',   path: '/monitoring',    label: 'Monitoring',       icon: MonitorIcon,      panelId: null },
  { id: 'database',     path: '/database',      label: 'Database',         icon: DatabaseIcon,     panelId: null },
  { id: 'integrations', path: '/integrations',  label: 'Integrations',     icon: IntegrationsIcon, panelId: null },
  { id: 'agent',        path: '/agent',         label: 'Agent',            icon: AgentIcon,        panelId: null },
];

export { ACTIVITY_BAR_WIDTH };

export default function ActivityBar() {
  const navigate = useNavigate();
  const location = useLocation();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const togglePanel = useUIStore((s) => s.togglePanel);
  const setActivePanel = useUIStore((s) => s.setActivePanel);
  const toggleMode = useUIStore((s) => s.toggleMode);

  // Warm every route chunk once the app is idle, so the FIRST click on any
  // feature is instant instead of waiting on the lazy chunk to compile.
  useEffect(() => { prefetchAllRoutesWhenIdle(); }, []);

  const bg = isDark ? '#101216' : '#F4F5F6';
  const borderColor = isDark ? 'rgba(255,255,255,0.09)' : '#E4E6E9';

  const handleNavClick = (item: NavItem) => {
    const basePath = location.pathname.split('/')[1] || '';
    const itemBase = item.path.split('/')[1] || '';
    const isCurrentRoute = basePath === itemBase;

    if (isCurrentRoute && item.panelId) {
      togglePanel(item.panelId);
    } else {
      navigate(item.path);
      setActivePanel(item.panelId);
    }
  };

  const isActivePath = (path: string) => {
    const basePath = location.pathname.split('/')[1] || '';
    const itemBase = path.split('/')[1] || '';
    return basePath === itemBase;
  };

  const iconBtnSx = (active: boolean) => ({
    width: 36,
    height: 36,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: '8px',
    cursor: 'pointer',
    position: 'relative' as const,
    color: active ? theme.palette.primary.main : theme.palette.text.disabled,
    bgcolor: active
      ? alpha(theme.palette.primary.main, isDark ? 0.12 : 0.08)
      : 'transparent',
    transition: 'all 0.15s',
    '&:hover': {
      color: active ? theme.palette.primary.main : theme.palette.text.secondary,
      bgcolor: active
        ? alpha(theme.palette.primary.main, isDark ? 0.16 : 0.12)
        : isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)',
    },
  });

  const activeIndicator = (
    <Box
      sx={{
        position: 'absolute',
        left: -6,
        top: '20%',
        height: '60%',
        width: 3,
        borderRadius: '0 3px 3px 0',
        bgcolor: theme.palette.primary.main,
      }}
    />
  );

  return (
    <Box
      sx={{
        width: ACTIVITY_BAR_WIDTH,
        height: '100%',
        flexShrink: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'space-between',
        bgcolor: bg,
        borderRight: `1px solid ${borderColor}`,
        py: 1,
        zIndex: theme.zIndex.drawer + 1,
      }}
    >
      {/* ═══ TOP GROUP: Logo + Nav ═══ */}
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 0.25,
        }}
      >
        {/* Logo — flat solid mark, no gradient/glow */}
        <Box
          sx={{
            width: 30,
            height: 30,
            borderRadius: '4px',
            bgcolor: theme.palette.primary.main,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            cursor: 'pointer',
            transition: 'background-color 0.12s',
            '&:hover': { bgcolor: theme.palette.primary.dark },
          }}
          onClick={() => {
            navigate('/');
            setActivePanel(null);
          }}
        >
          <LogoIcon sx={{ color: '#fff', fontSize: 16 }} />
        </Box>


        {/* Nav Icons */}
        {NAV_ITEMS.map((item) => {
          const active = isActivePath(item.path);
          return (
            <Tooltip key={item.id} title={item.label} placement="right" arrow>
              <Box
                onClick={() => handleNavClick(item)}
                onMouseEnter={() => prefetchRoute(item.path)}
                sx={iconBtnSx(active)}
              >
                {active && activeIndicator}
                <item.icon sx={{ fontSize: 20 }} />
              </Box>
            </Tooltip>
          );
        })}
      </Box>

      {/* ═══ BOTTOM GROUP: Settings + Theme ═══ */}
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 0.5,
        }}
      >
        <Tooltip title="Settings" placement="right" arrow>
          <Box
            onClick={() => {
              navigate('/settings');
              setActivePanel(null);
            }}
            onMouseEnter={() => prefetchRoute('/settings')}
            sx={iconBtnSx(location.pathname === '/settings')}
          >
            {location.pathname === '/settings' && activeIndicator}
            <SettingsIcon sx={{ fontSize: 20 }} />
          </Box>
        </Tooltip>

        <Tooltip title={isDark ? 'Light mode' : 'Dark mode'} placement="right" arrow>
          <Box
            onClick={toggleMode}
            sx={{
              width: 36,
              height: 36,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              borderRadius: '8px',
              cursor: 'pointer',
              color: theme.palette.text.disabled,
              transition: 'all 0.15s',
              '&:hover': {
                color: theme.palette.warning.main,
                bgcolor: isDark
                  ? 'rgba(255,255,255,0.05)'
                  : 'rgba(0,0,0,0.04)',
              },
            }}
          >
            {isDark ? (
              <DarkMode sx={{ fontSize: 18 }} />
            ) : (
              <LightMode sx={{ fontSize: 18 }} />
            )}
          </Box>
        </Tooltip>
      </Box>
    </Box>
  );
}
