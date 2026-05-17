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

export type ConfidenceLevel = 'high' | 'medium' | 'low';
export type HallucinationRisk = 'low' | 'medium' | 'high';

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
  // Phase 3 confidence scoring
  confidence_score: number | null;
  confidence_level: ConfidenceLevel | null;
  hallucination_risk: HallucinationRisk | null;
  confidence_reason: string | null;
  // Phase 5 — agent thinking steps
  thinking_steps?: Array<{
    agent: string;
    step: string;
    icon: string;
    elapsed_ms?: number;
    provider?: string;
    model?: string;
  }> | null;
}

/** Emitted by the backend as `event: citations` SSE event */
export interface CitationsSSEEvent {
  citations: Citation[];
  retrieval_time_ms?: number | null;
  generation_time_ms?: number | null;
  total_time_ms?: number | null;
  confidence_score?: number | null;
  confidence_level?: ConfidenceLevel | null;
  hallucination_risk?: HallucinationRisk | null;
  confidence_reason?: string | null;
  thinking_steps?: Array<{
    agent: string;
    step: string;
    icon: string;
    elapsed_ms?: number;
    provider?: string;
    model?: string;
  }> | null;
}

