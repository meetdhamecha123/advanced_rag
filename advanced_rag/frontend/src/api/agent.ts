/**
 * Unified Agent API — client for POST /agent/run (RAG answer + MCP action)
 * plus the confirmation endpoints used to resolve destructive steps.
 */

import client, { API_BASE } from './client';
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
  history?: { role: string; content: string }[];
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

// ── Autonomous agentic loop (SSE streaming "thinking process") ───────────────

export type AgentStreamPhase =
  | 'start' | 'reason' | 'retrieve' | 'act' | 'finish' | 'give_up' | 'synthesize';

export interface ThinkingEvent {
  phase: AgentStreamPhase;
  title: string;
  detail: string;
  icon: string;
  status: 'running' | 'done' | 'failed';
}

export interface ActionEvent {
  provider: string;
  action: string;
  params: Record<string, unknown>;
  status: 'running' | 'completed' | 'failed';
  summary?: string;
  label?: string;   // human label, e.g. "🌐 techcrunch.com" or "🔎 <query>"
}

export type AgentStreamEvent =
  | { type: 'thinking'; data: ThinkingEvent }
  | { type: 'iteration'; data: { n: number; max: number } }
  | { type: 'action'; data: ActionEvent }
  | { type: 'clarify'; data: { question: string; options: string[] } }
  | { type: 'answer_delta'; data: string }
  | { type: 'answer'; data: string }
  | { type: 'done'; data: { iterations: number; achieved: boolean; needs_input?: boolean } }
  | { type: 'error'; data: string };

/**
 * Stream the autonomous agent loop over SSE. The agent thinks, acts on connected
 * tools, observes the result, and repeats until it achieves the goal (or gives
 * up). `onEvent` fires for every reasoning step, action, and the final answer.
 */
export const runAgentStream = async (
  req: AgentRunRequest,
  onEvent: (event: AgentStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> => {
  const res = await fetch(`${API_BASE}/agent/run/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
    signal,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  const reader = res.body?.getReader();
  if (!reader) throw new Error('No response body');

  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() ?? '';
    for (const line of lines) {
      if (line.startsWith('data: ')) {
        try {
          onEvent(JSON.parse(line.slice(6)) as AgentStreamEvent);
        } catch {
          /* skip malformed / keep-alive lines */
        }
      }
    }
  }
};

export const getPending = async (): Promise<PendingConfirmation[]> => {
  const { data } = await client.get<{ pending: PendingConfirmation[] }>('/mcp/pending');
  return data.pending || [];
};

export const confirmPending = (executionId: string) =>
  client.post(`/mcp/confirm/${encodeURIComponent(executionId)}`);

export const cancelPending = (executionId: string) =>
  client.post(`/mcp/cancel/${encodeURIComponent(executionId)}`);
