/**
 * useDocuments — document list + upload + delete hooks.
 * Centralised here so any page/component can share the same cache key.
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { documentsApi } from '@/api/documents';

export const DOCS_KEY = ['documents', 'list'] as const;

// ── Paginated list (with optional status filter) ─────────────────────────────
export function useDocuments(page = 1, pageSize = 20, status?: string) {
  return useQuery({
    queryKey: [...DOCS_KEY, page, pageSize, status ?? 'all'],
    queryFn: () => documentsApi.list(page, pageSize, status),
    staleTime: 15_000,
  });
}

// ── Single document ──────────────────────────────────────────────────────────
export function useDocument(id: string | null) {
  return useQuery({
    queryKey: ['documents', 'detail', id],
    queryFn: () => documentsApi.get(id!),
    enabled: !!id,
    staleTime: 10_000,
  });
}

// ── Upload ───────────────────────────────────────────────────────────────────
export function useUploadDocument() {
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  return useMutation({
    mutationFn: (file: File) => documentsApi.upload(file),
    onSuccess: (doc) => {
      queryClient.invalidateQueries({ queryKey: DOCS_KEY });
      enqueueSnackbar(`"${doc.name}" uploaded and queued for processing`, {
        variant: 'success',
      });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Upload failed: ${err.message}`, { variant: 'error' });
    },
  });
}

// ── Delete ───────────────────────────────────────────────────────────────────
export function useDeleteDocument() {
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();

  return useMutation({
    mutationFn: (id: string) => documentsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: DOCS_KEY });
      enqueueSnackbar('Document deleted', { variant: 'info' });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Delete failed: ${err.message}`, { variant: 'error' });
    },
  });
}
