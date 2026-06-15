/**
 * Unified Agent API — client for POST /agent/run (RAG answer + MCP action)
 * plus the confirmation endpoints used to resolve destructive steps.
 */

import client from './client';
import type { Citation } from '@/types/query';

// ── Types ───────────────────────────────────────────────────────────────────

export interface PlannedAction {
  provider: string;
  action: string;
  params: Record<string, unknown>;
}

export interface WorkflowStep {
  index: number;
  provider: string;
  action: string;
  status: string;
  safety: string;
  needs_confirmation: boolean;
  elapsed_ms: number;
  error?: string | null;
}

export interface PendingConfirmation {
  execution_id: string;       // composite gate key: "<exec>-step-<n>"
  provider: string;
  action: string;
  params: Record<string, unknown>;
  description: string;
  safety_level: string;
}

export interface AgentWorkflow {
  execution_id: string;
  status: string;
  total_elapsed_ms: number;
  steps: WorkflowStep[];
  pending_confirmation: PendingConfirmation | null;
}

export interface AgentRunResponse {
  prompt: string;
  answer: string;
  citations: Citation[];
  confidence_score: number | null;
  confidence_level: string | null;
  needs_rag: boolean;
  rag_query: string | null;
  planned_actions: PlannedAction[];
  workflow: AgentWorkflow | null;
  error: string | null;
  elapsed_ms: number;
}

export interface AgentRunRequest {
  prompt: string;
  user_id?: string;
  document_ids?: string[] | null;
  top_k?: number;
  use_reasoning?: boolean;
}

// ── API Calls ───────────────────────────────────────────────────────────────

/**
 * Run the unified agent. NOTE: when the plan includes a destructive action,
 * this request stays open server-side until the action is confirmed/cancelled
 * (or times out). Poll getPending() and call confirmPending()/cancelPending()
 * to resolve it — this promise then settles with the final result.
 */
export const runAgent = async (req: AgentRunRequest) => {
  const { data } = await client.post<AgentRunResponse>('/agent/run', req);
  return data;
};

export const getPending = async (): Promise<PendingConfirmation[]> => {
  const { data } = await client.get<{ pending: PendingConfirmation[] }>('/mcp/pending');
  return data.pending || [];
};

export const confirmPending = (executionId: string) =>
  client.post(`/mcp/confirm/${encodeURIComponent(executionId)}`);

export const cancelPending = (executionId: string) =>
  client.post(`/mcp/cancel/${encodeURIComponent(executionId)}`);
