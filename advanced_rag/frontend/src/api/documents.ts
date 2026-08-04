import client, { withApiKey } from './client';
import type {
  DocumentListResponse,
  DocumentMetadata,
  DocumentUploadResponse,
  DocumentDeleteResponse,
  DocumentPreview,
} from '@/types/document';

export const documentsApi = {
  list: async (page = 1, pageSize = 20, status?: string) => {
    const params: Record<string, unknown> = { page, page_size: pageSize };
    if (status) params.status = status;
    const { data } = await client.get<DocumentListResponse>('/documents/', { params });
    return data;
  },

  get: async (id: string) => {
    const { data } = await client.get<DocumentMetadata>(`/documents/${id}`);
    return data;
  },

  upload: async (file: File, name?: string, onProgress?: (pct: number) => void) => {
    const form = new FormData();
    form.append('file', file);
    if (name) form.append('name', name);
    const { data } = await client.post<DocumentUploadResponse>('/documents/', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 300_000,
      onUploadProgress: (e) => {
        if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100));
      },
    });
    return data;
  },

  batchUpload: async (files: File[], onProgress?: (pct: number) => void) => {
    const form = new FormData();
    files.forEach((f) => form.append('files', f));
    const { data } = await client.post<DocumentUploadResponse[]>('/documents/batch', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 600_000,
      onUploadProgress: (e) => {
        if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100));
      },
    });
    return data;
  },

  delete: async (id: string) => {
    const { data } = await client.delete<DocumentDeleteResponse>(`/documents/${id}`);
    return data;
  },

  preview: async (id: string, page?: number) => {
    const params = page ? { page } : {};
    const { data } = await client.get<DocumentPreview>(`/documents/${id}/preview`, { params });
    return data;
  },

  retry: async (id: string) => {
    const { data } = await client.post(`/documents/${id}/retry`);
    return data;
  },

  getStatus: async (name: string) => {
    const { data } = await client.get('/documents/status', { params: { name } });
    return data;
  },

  // Both are consumed by the BROWSER directly (<a href> download, <iframe>/<img> src),
  // so they need the key in the query string — a navigation cannot send X-API-Key.
  downloadUrl: (id: string) =>
    withApiKey(`${client.defaults.baseURL}/documents/${id}/download`),

  /** URL that serves the file inline (read-only, browser-native viewer) */
  viewUrl: (id: string) =>
    withApiKey(`${client.defaults.baseURL}/documents/${id}/view`),

  purgeAll: async () => {
    const { data } = await client.delete('/documents/all/purge', {
      params: { confirm: true },
    });
    return data;
  },

  /** Pre-warm a document's chunks into memory for fast retrieval */
  warm: async (id: string) => {
    const { data } = await client.post(`/documents/${id}/warm`);
    return data;
  },

  /** Get warm cache status */
  warmStatus: async () => {
    const { data } = await client.get('/documents/warm/status');
    return data;
  },
};
