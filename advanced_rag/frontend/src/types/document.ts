// ── Document Types (mirrors app/api/v1/schemas/document.py) ─────────────────

export interface DocumentUploadResponse {
  document_id: string;
  name: string;
  original_filename: string;
  file_size: number;
  mime_type: string;
  status: DocumentStatus;
  message: string;
}

export interface DocumentMetadata {
  id: string;
  name: string;
  original_filename: string;
  file_size: number;
  mime_type: string;
  file_extension: string | null;
  status: DocumentStatus;
  chunk_count: number | null;
  chunks_completed: number | null;
  total_chunks: number | null;
  page_count: number | null;
  title: string | null;
  author: string | null;
  language: string | null;
  word_count: number | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  indexed_at: string | null;
}

export interface DocumentListResponse {
  total: number;
  page: number;
  page_size: number;
  documents: DocumentMetadata[];
}

export interface DocumentDeleteResponse {
  document_id: string;
  message: string;
}

export type DocumentStatus = 'pending' | 'processing' | 'indexed' | 'failed' | 'deleting';

export interface DocumentPreviewPage {
  page_number: number;
  word_count: number;
  content: string;
}

export interface DocumentPreview {
  document_id: string;
  total_pages: number;
  pages: DocumentPreviewPage[];
}
