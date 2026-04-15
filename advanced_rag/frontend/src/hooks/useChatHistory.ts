/**
 * TanStack Query hook for fetching chat message history.
 * Polls lightly (10s) to stay in sync without hammering the backend.
 */

import { useQuery } from '@tanstack/react-query';
import { chatApi } from '@/api/chat';

export const historyKey = (sessionId: string) =>
  ['chat', 'history', sessionId] as const;

export function useChatHistory(sessionId: string | null) {
  return useQuery({
    queryKey: historyKey(sessionId ?? ''),
    queryFn: () => chatApi.getHistory(sessionId!),
    enabled: !!sessionId,
    staleTime: 5_000,
    refetchInterval: false, // Only refetch on mutation invalidation
  });
}
