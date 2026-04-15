import client from './client';

export const cacheApi = {
  stats: async () => {
    const { data } = await client.get('/cache/stats');
    return data;
  },
  flush: async () => {
    const { data } = await client.delete('/cache/flush');
    return data;
  },
  invalidateDocument: async (docId: string) => {
    const { data } = await client.delete(`/cache/invalidate/${docId}`);
    return data;
  },
};
