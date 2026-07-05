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

/**
 * After first paint, warm route chunks during idle time — but ONE AT A TIME with a gap,
 * never all at once. In the Vite dev server each import() compiles that route's whole
 * import subtree; firing all 11 together spikes the CPU and freezes the UI right after
 * load. Staggering keeps each compile small and lets clicks/hover-prefetch take priority.
 */
export function prefetchAllRoutesWhenIdle(): void {
  const paths = Object.keys(routeLoaders);
  let i = 0;
  const idle = (cb: () => void) => {
    const w = window as unknown as {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => void;
    };
    if (typeof w.requestIdleCallback === 'function') w.requestIdleCallback(cb, { timeout: 2000 });
    else setTimeout(cb, 300);
  };
  const step = () => {
    if (i >= paths.length) return;
    prefetchRoute(paths[i++]);
    setTimeout(() => idle(step), 600); // ~0.6s between routes — gentle, no burst
  };
  idle(step);
}
