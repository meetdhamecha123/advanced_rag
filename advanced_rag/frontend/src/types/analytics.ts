// ── Analytics Types (mirrors app/api/v1/endpoints/analytics.py) ──────────────

export interface SystemOverview {
  total_documents: number;
  indexed_documents: number;
  processing_documents: number;
  failed_documents: number;
  total_chunks: number;
  total_pages: number;
  total_chat_sessions: number;
  total_messages: number;
  storage_bytes: number;
}

export interface QueryStats {
  total_queries: number;
  avg_retrieval_ms: number | null;
  avg_generation_ms: number | null;
  cache_hit_count: number;
  cache_hit_rate: number;
  queries_last_24h: number;
  queries_last_7d: number;
}

export interface DocumentAnalytics {
  document_id: string;
  document_name: string;
  status: string;
  chunk_count: number | null;
  page_count: number | null;
  chat_sessions_using: number;
  total_queries: number;
}
