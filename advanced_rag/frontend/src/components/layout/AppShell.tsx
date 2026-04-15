/**
 * AppShell — root layout: responsive sidebar + topbar + animated page content.
 *
 * Responsive logic:
 *   Desktop (≥900px) → persistent drawer
 *   Mobile  (<900px) → temporary overlay drawer (auto-closes on navigate)
 *
 * Also mounts global keyboard shortcuts once here.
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

  // Register global keyboard shortcuts
  useKeyboardShortcuts();

  // On mobile: auto-close sidebar on route change
  useEffect(() => {
    if (isMobile) setSidebarOpen(false);
  }, [location.pathname, isMobile, setSidebarOpen]);

  // On desktop: restore sidebar open state; on mobile force-close if it was open
  useEffect(() => {
    if (!isMobile && !sidebarOpen) setSidebarOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isMobile]);

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh', bgcolor: 'background.default' }}>
      <Sidebar width={SIDEBAR_WIDTH} isMobile={isMobile} />

      <Box
        component="main"
        sx={{
          flexGrow: 1,
          display: 'flex',
          flexDirection: 'column',
          minHeight: '100vh',
          minWidth: 0, // Prevent overflow from flex child
        }}
      >
        <TopBar />

        <Box sx={{ flexGrow: 1, px: { xs: 1.5, sm: 3 }, pt: 1.5, pb: 4, overflow: 'auto' }}>
          <PageTransition>
            <Outlet />
          </PageTransition>
        </Box>
      </Box>
    </Box>
  );
}
