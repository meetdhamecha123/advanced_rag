/**
 * useDocumentStatus — polls a single document until it reaches a terminal state.
 * Polling stops automatically when status is 'indexed' or 'failed'.
 */

import { useQuery } from '@tanstack/react-query';
import { documentsApi } from '@/api/documents';

const TERMINAL_STATES = new Set(['indexed', 'failed']);

export function useDocumentStatus(id: string | null) {
  return useQuery({
    queryKey: ['documents', 'status', id],
    queryFn: () => documentsApi.get(id!),
    enabled: !!id,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status && TERMINAL_STATES.has(status) ? false : 2_000; // Poll every 2s
    },
    staleTime: 0,
  });
}
