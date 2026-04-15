/**
 * TanStack Query hooks for Chat Sessions.
 * Covers: list, create, delete sessions.
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { chatApi } from '@/api/chat';
import { useUIStore } from '@/stores/useUIStore';
import type { ChatSessionCreate } from '@/types/chat';

export const SESSIONS_KEY = ['chat', 'sessions'] as const;

// ── List all sessions ────────────────────────────────────────────────────────
export function useChatSessions(page = 1, pageSize = 50) {
  return useQuery({
    queryKey: [...SESSIONS_KEY, page, pageSize],
    queryFn: () => chatApi.listSessions(page, pageSize),
    staleTime: 10_000,
  });
}

// ── Create a new session ─────────────────────────────────────────────────────
export function useCreateSession() {
  const queryClient = useQueryClient();
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  return useMutation({
    mutationFn: (req: ChatSessionCreate) => chatApi.createSession(req),
    onSuccess: (session) => {
      setActiveChatId(session.id);
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
    },
  });
}

// ── Delete a session ─────────────────────────────────────────────────────────
export function useDeleteSession() {
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();
  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  return useMutation({
    mutationFn: (id: string) => chatApi.deleteSession(id),
    onSuccess: (_data, id) => {
      if (activeChatId === id) setActiveChatId(null);
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
      enqueueSnackbar('Session deleted', { variant: 'info' });
    },
    onError: () => {
      enqueueSnackbar('Failed to delete session', { variant: 'error' });
    },
  });
}
