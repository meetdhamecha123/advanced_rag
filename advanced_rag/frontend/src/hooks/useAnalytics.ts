import { useQuery } from '@tanstack/react-query';
import { analyticsApi } from '@/api/analytics';

export const OVERVIEW_KEY = ['analytics', 'overview'] as const;
export const QUERY_STATS_KEY = ['analytics', 'queries'] as const;
export const DOC_ANALYTICS_KEY = (id: string) => ['analytics', 'documents', id] as const;

export function useAnalyticsOverview() {
  return useQuery({
    queryKey: OVERVIEW_KEY,
    queryFn: analyticsApi.overview,
    staleTime: 30_000,
  });
}

export function useQueryStats() {
  return useQuery({
    queryKey: QUERY_STATS_KEY,
    queryFn: analyticsApi.queryStats,
    staleTime: 30_000,
  });
}

export function useDocumentAnalytics(documentId: string | null) {
  return useQuery({
    queryKey: DOC_ANALYTICS_KEY(documentId ?? ''),
    queryFn: () => analyticsApi.documentAnalytics(documentId!),
    enabled: !!documentId,
    staleTime: 30_000,
  });
}
