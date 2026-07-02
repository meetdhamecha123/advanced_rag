/**
 * Central lazy route loaders — ONE source of truth for both React.lazy (App.tsx)
 * and route prefetching (ActivityBar hover + idle warm-up).
 *
 * Why: a dynamic import() is cached by the bundler, so prefetching a route's chunk
 * on hover (or when the app goes idle) makes the subsequent React.lazy load on click
 * resolve instantly — no "stuck on the old page while the chunk compiles" gap.
 */

export const routeLoaders = {
  '/':              () => import('@/pages/Workspace'),
  '/dashboard':     () => import('@/pages/Dashboard'),
  '/documents':     () => import('@/pages/Documents'),
  '/documents/:id': () => import('@/pages/DocumentDetail'),
  '/chat':          () => import('@/pages/Chat'),
  '/settings':      () => import('@/pages/Settings'),
  '/viewer':        () => import('@/pages/Viewer'),
  '/monitoring':    () => import('@/pages/Monitoring'),
  '/database':      () => import('@/pages/Database'),
  '/integrations':  () => import('@/pages/Integrations'),
  '/agent':         () => import('@/pages/Agent'),
} as const;

type RouteKey = keyof typeof routeLoaders;

const warmed = new Set<string>();

/** Warm the chunk for a path (e.g. on nav hover). Safe to call repeatedly. */
export function prefetchRoute(path: string): void {
  const key = `/${path.split('/')[1] || ''}` as RouteKey;
  const loader = routeLoaders[key];
  if (loader && !warmed.has(key)) {
    warmed.add(key);
    loader().catch(() => warmed.delete(key)); // let a failed prefetch retry later
  }
}

/** After first paint, warm every route chunk during idle time so all clicks are instant. */
export function prefetchAllRoutesWhenIdle(): void {
  const run = () => {
    for (const p of Object.keys(routeLoaders)) prefetchRoute(p);
  };
  const w = window as unknown as {
    requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void;
  };
  if (typeof w.requestIdleCallback === 'function') w.requestIdleCallback(run, { timeout: 3000 });
  else setTimeout(run, 1500);
}
