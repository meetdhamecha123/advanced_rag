// ── Chat Types (mirrors app/api/v1/schemas/chat.py) ─────────────────────────

export interface ChatSessionCreate {
  title?: string;
  document_ids?: string[] | null;
  document_id?: string | null; // backward compat
}

export interface ChatSession {
  id: string;
  title: string;
  document_ids: string[] | null;
  document_id: string | null; // backward compat
  created_at: string;
  updated_at: string;
}

export interface ChatSessionListResponse {
  total: number;
  page: number;
  page_size: number;
  sessions: ChatSession[];
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  retrieval_time_ms: number | null;
  generation_time_ms: number | null;
  from_cache: number;
  created_at: string;
  // Phase 3 confidence fields
  confidence_score: number | null;
  confidence_level: 'high' | 'medium' | 'low' | null;
  hallucination_risk: 'low' | 'medium' | 'high' | null;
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
  // Phase 5 — follow-up suggestions
  follow_up_suggestions?: string[] | null;
}

export interface ChatHistoryResponse {
  session_id: string;
  title: string;
  document_ids: string[] | null;
  document_id: string | null;
  messages: ChatMessage[];
  total_messages: number;
}

export interface ChatQueryRequest {
  query: string;
  document_ids?: string[];
  top_k?: number;
  use_reasoning?: boolean;
  use_cache?: boolean;
  /** Model tier for this message; 'auto' lets the backend classifier pick. */
  model_mode?: ModelMode;
}

/** Model tiers selectable per message. Mirrors the Agent's picker. */
export type ModelMode = 'auto' | 'opus' | 'sonnet' | 'haiku';
