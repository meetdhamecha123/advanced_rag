/**
 * Mutation hook for sending a chat message.
 * On success: invalidates history + sessions query so UI updates immediately.
 */

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { chatApi } from '@/api/chat';
import { SESSIONS_KEY } from './useChatSessions';
import { historyKey } from './useChatHistory';
import type { ChatQueryRequest } from '@/types/chat';

export function useSendMessage(sessionId: string | null) {
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  return useMutation({
    mutationFn: (req: ChatQueryRequest) => {
      if (!sessionId) throw new Error('No active session');
      return chatApi.sendMessage(sessionId, req);
    },
    onSuccess: () => {
      if (!sessionId) return;
      queryClient.invalidateQueries({ queryKey: historyKey(sessionId) });
      queryClient.invalidateQueries({ queryKey: SESSIONS_KEY });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Error: ${err.message}`, { variant: 'error' });
    },
  });
}
