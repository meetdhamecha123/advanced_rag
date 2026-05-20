/**
 * AppShell — root layout: ActivityBar + SidePanel + TopBar + page content.
 *
 * Height chain (critical for Viewer full-height):
 *   html/body → 100vh
 *   root Box  → height: 100vh   (constrained, not just min)
 *   main      → flex: 1 + minHeight: 0
 *   content   → flex: 1 + minHeight: 0
 *   PageTransition → flex: 1 + minHeight: 0
 *   <Page />  → flex: 1 + minHeight: 0
 */

import { Box } from '@mui/material';
import { Outlet, useLocation } from 'react-router-dom';
import ActivityBar from './ActivityBar';
import SidePanel from './SidePanel';
import TopBar from './TopBar';
import PageTransition from '@/components/common/PageTransition';
import { useKeyboardShortcuts } from '@/hooks/useKeyboardShortcuts';

export default function AppShell() {
  const location = useLocation();

  useKeyboardShortcuts();

  const isViewer = location.pathname === '/viewer';
  const isWorkspace = location.pathname === '/';
  const isDatabase = location.pathname === '/database';
  const isFullWidth = isViewer || isWorkspace || isDatabase;

  return (
    <Box sx={{ display: 'flex', height: '100vh', overflow: 'hidden', bgcolor: 'background.default' }}>
      {/* Icon rail — always visible */}
      <ActivityBar />

      {/* Contextual side panel — hidden on workspace (has its own sidebar) */}
      {!isWorkspace && <SidePanel />}

      {/* Main content area */}
      <Box
        component="main"
        sx={{
          flex: 1,
          display: 'flex',
          flexDirection: 'column',
          minWidth: 0,
          minHeight: 0,
          height: '100%',
          overflow: 'hidden',
        }}
      >
        <TopBar />

        {/* Content area */}
        <Box
          sx={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            px: isFullWidth ? 0 : { xs: 1.5, sm: 3 },
            pt: isFullWidth ? 0 : 1.5,
            pb: isFullWidth ? 0 : 4,
            overflow: isFullWidth ? 'hidden' : 'auto',
          }}
        >
          <PageTransition>
            <Outlet />
          </PageTransition>
        </Box>
      </Box>
    </Box>
  );
}
