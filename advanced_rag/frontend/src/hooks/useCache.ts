/**
 * useCache — cache stats and flush hooks.
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { cacheApi } from '@/api/cache';

export const CACHE_KEY = ['cache', 'stats'] as const;

export function useCacheStats() {
  return useQuery({
    queryKey: CACHE_KEY,
    queryFn: () => cacheApi.stats(),
    staleTime: 30_000,
  });
}

export function useFlushCache() {
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  return useMutation({
    mutationFn: () => cacheApi.flush(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: CACHE_KEY });
      enqueueSnackbar('Cache flushed successfully', { variant: 'success' });
    },
    onError: () => {
      enqueueSnackbar('Failed to flush cache', { variant: 'error' });
    },
  });
}
