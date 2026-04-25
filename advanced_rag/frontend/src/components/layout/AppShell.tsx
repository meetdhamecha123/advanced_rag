/**
 * AppShell — root layout: responsive sidebar + topbar + animated page content.
 *
 * Height chain (critical for Viewer full-height):
 *   html/body → 100vh
 *   root Box  → height: 100vh   (constrained, not just min)
 *   main      → flex: 1 + minHeight: 0
 *   content   → flex: 1 + minHeight: 0
 *   PageTransition → flex: 1 + minHeight: 0
 *   <Page />  → flex: 1 + minHeight: 0
 */

import { useEffect } from 'react';
import { Box, useMediaQuery } from '@mui/material';
import { Outlet, useLocation } from 'react-router-dom';
import { useTheme } from '@mui/material/styles';
import Sidebar from './Sidebar';
import TopBar from './TopBar';
import PageTransition from '@/components/common/PageTransition';
import { useUIStore } from '@/stores/useUIStore';
import { useKeyboardShortcuts } from '@/hooks/useKeyboardShortcuts';

const SIDEBAR_WIDTH = 260;

export default function AppShell() {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const location = useLocation();

  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);

  useKeyboardShortcuts();

  useEffect(() => {
    if (isMobile) setSidebarOpen(false);
  }, [location.pathname, isMobile, setSidebarOpen]);

  useEffect(() => {
    if (!isMobile && !sidebarOpen) setSidebarOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isMobile]);

  const isViewer = location.pathname === '/viewer';

  return (
    // height:100vh (not minHeight) so flex children can fill exact viewport
    <Box sx={{ display: 'flex', height: '100vh', overflow: 'hidden', bgcolor: 'background.default' }}>
      <Sidebar width={SIDEBAR_WIDTH} isMobile={isMobile} />

      <Box
        component="main"
        sx={{
          flex: 1,
          display: 'flex',
          flexDirection: 'column',
          minWidth: 0,
          minHeight: 0,
          height: '100%',       // fill the 100vh parent
          overflow: 'hidden',
        }}
      >
        <TopBar />

        {/* Content area — no padding on Viewer route so split-panel fills everything */}
        <Box
          sx={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            px: isViewer ? 0 : { xs: 1.5, sm: 3 },
            pt: isViewer ? 0 : 1.5,
            pb: isViewer ? 0 : 4,
            overflow: isViewer ? 'hidden' : 'auto',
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
