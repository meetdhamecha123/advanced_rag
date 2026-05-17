import client from './client';
import type { SystemOverview, QueryStats, DocumentAnalytics } from '@/types/analytics';

export const analyticsApi = {
  overview: async () => {
    const { data } = await client.get<SystemOverview>('/analytics/overview');
    return data;
  },
  queryStats: async () => {
    const { data } = await client.get<QueryStats>('/analytics/queries');
    return data;
  },
  documentAnalytics: async (documentId: string) => {
    const { data } = await client.get<DocumentAnalytics>(`/analytics/documents/${documentId}`);
    return data;
  },
};
