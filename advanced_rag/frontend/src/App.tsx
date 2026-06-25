import { lazy, Suspense, useMemo } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReactQueryDevtools } from '@tanstack/react-query-devtools';
import { ThemeProvider } from '@mui/material/styles';
import CssBaseline from '@mui/material/CssBaseline';
import { SnackbarProvider } from 'notistack';
import { CircularProgress, Box } from '@mui/material';
import { getAppTheme } from '@/theme/theme';
import { useUIStore } from '@/stores/useUIStore';
import ErrorBoundary from '@/components/common/ErrorBoundary';
import AppShell from '@/components/layout/AppShell';

// ── Lazy-loaded pages (code-split per route) ────────────────────────────────
const Dashboard     = lazy(() => import('@/pages/Dashboard'));
const Documents     = lazy(() => import('@/pages/Documents'));
const DocumentDetail = lazy(() => import('@/pages/DocumentDetail'));
const Chat          = lazy(() => import('@/pages/Chat'));
const Settings      = lazy(() => import('@/pages/Settings'));
const Viewer        = lazy(() => import('@/pages/Viewer'));
const Workspace     = lazy(() => import('@/pages/Workspace'));
const Monitoring    = lazy(() => import('@/pages/Monitoring'));
const Database      = lazy(() => import('@/pages/Database'));
const Integrations  = lazy(() => import('@/pages/Integrations'));
const MCPChat       = lazy(() => import('@/pages/MCPChat'));
const Agent         = lazy(() => import('@/pages/Agent'));

// ── TanStack Query client ───────────────────────────────────────────────────
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,       // 30s — data stays fresh
      gcTime: 5 * 60_000,     // 5min — garbage collect unused cache
      retry: 1,
      refetchOnWindowFocus: true,
    },
  },
});

function PageLoader() {
  return (
    <Box
      sx={{
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        height: '60vh',
      }}
    >
      <CircularProgress />
    </Box>
  );
}

export default function App() {
  const mode = useUIStore((s) => s.mode);
  const theme = useMemo(() => getAppTheme(mode), [mode]);

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider theme={theme}>
          <CssBaseline />
          <SnackbarProvider
            maxSnack={3}
            autoHideDuration={4000}
            anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
          >
            <BrowserRouter>
              <Routes>
                <Route element={<AppShell />}>
                  <Route
                    index
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Workspace />
                      </Suspense>
                    }
                  />
                  <Route
                    path="dashboard"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Dashboard />
                      </Suspense>
                    }
                  />
                  <Route
                    path="documents"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Documents />
                      </Suspense>
                    }
                  />
                  <Route
                    path="documents/:id"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <DocumentDetail />
                      </Suspense>
                    }
                  />
                  <Route
                    path="chat"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Chat />
                      </Suspense>
                    }
                  />
                  <Route
                    path="settings"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Settings />
                      </Suspense>
                    }
                  />
                  <Route
                    path="viewer"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Viewer />
                      </Suspense>
                    }
                  />
                  <Route
                    path="monitoring"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Monitoring />
                      </Suspense>
                    }
                  />
                  <Route
                    path="database"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Database />
                      </Suspense>
                    }
                  />
                  <Route
                    path="integrations"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Integrations />
                      </Suspense>
                    }
                  />
                  <Route
                    path="mcp-chat"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <MCPChat />
                      </Suspense>
                    }
                  />
                  <Route
                    path="agent"
                    element={
                      <Suspense fallback={<PageLoader />}>
                        <Agent />
                      </Suspense>
                    }
                  />
                </Route>
              </Routes>
            </BrowserRouter>
          </SnackbarProvider>
        </ThemeProvider>
        {/* <ReactQueryDevtools initialIsOpen={false} buttonPosition="bottom-left" /> */}
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
