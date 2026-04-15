// ── Query & Response Types (mirrors app/api/v1/schemas/query.py + response.py)

export interface QueryRequest {
  query: string;
  document_ids?: string[] | null;
  document_id?: string | null; // backward compat
  top_k?: number;
  use_reasoning?: boolean;
  use_cache?: boolean;
  stream?: boolean;
}

export interface Citation {
  document_id: string;
  document_name: string;
  chunk_id: string;
  page_number: number | null;
  score: number;
  text_snippet: string;
}

export interface RAGResponse {
  answer: string;
  citations: Citation[];
  query: string;
  document_id: string | null;
  document_ids: string[] | null;
  from_cache: boolean;
  retrieval_strategy: string;
  retrieval_time_ms: number | null;
  generation_time_ms: number | null;
  total_time_ms: number | null;
  reasoning_trace: string[] | null;
  sub_queries: string[] | null;
}
