/**
 * useHealth — system health check hooks.
 */

import { useQuery } from '@tanstack/react-query';
import { healthApi } from '@/api/health';

export function useHealth() {
  return useQuery({
    queryKey: ['health', 'live'],
    queryFn: () => healthApi.liveness(),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}

export function useHealthReady() {
  return useQuery({
    queryKey: ['health', 'ready'],
    queryFn: () => healthApi.readiness(),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}
