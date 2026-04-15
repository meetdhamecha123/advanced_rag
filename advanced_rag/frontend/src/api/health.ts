import client from './client';
import type { HealthResponse } from '@/types/health';

export const healthApi = {
  liveness: async () => {
    const { data } = await client.get<HealthResponse>('/health/');
    return data;
  },
  readiness: async () => {
    const { data } = await client.get<HealthResponse>('/health/ready');
    return data;
  },
};
