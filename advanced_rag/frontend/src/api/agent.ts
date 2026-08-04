/**
 * Unified Agent API — client for POST /agent/run (RAG answer + MCP action)
 * plus the confirmation endpoints used to resolve destructive steps.
 */

import client, { API_BASE, authHeaders } from './client';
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
  connection_ids?: string[] | null;
  session_id?: string | null;
  top_k?: number;
  use_reasoning?: boolean;
  history?: { role: string; content: string }[];
  deep_research?: boolean;   // multi-round web research planner (Tavily+Exa+Firecrawl)
  web_search?: boolean;      // nudge the agent to prefer a live web lookup (lighter than deep)
  model_mode?: 'opus' | 'sonnet' | 'haiku' | 'auto';   // model tier (per-question); 'auto' lets backend pick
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
  | 'start' | 'reason' | 'retrieve' | 'act' | 'finish' | 'give_up' | 'synthesize'
  // Orchestration trace: the deterministic execution plan, and the verifier's verdict
  // that every delivery constraint actually ran (agentic_loop `_plan_directive`/`_verify_delivery`).
  | 'plan' | 'verify'
  // Which Claude model this question is running on (Opus/Sonnet/Haiku), from the selector.
  | 'model'
  // Website → structured table pipeline (crawl / extract / write), streamed live.
  | 'scrape';

export interface ThinkingEvent {
  phase: AgentStreamPhase;
  title: string;
  detail: string;
  icon: string;
  status: 'running' | 'done' | 'failed';
}

export interface SearchResult {
  title: string;
  url: string;
}

export interface SearchPayload {
  query: string;
  answer?: string;
  results: SearchResult[];
}

export interface ActionEvent {
  provider: string;
  action: string;
  params: Record<string, unknown>;
  status: 'running' | 'completed' | 'failed';
  summary?: string;
  label?: string;   // human label, e.g. "🌐 techcrunch.com" or "🔎 <query>"
  search?: SearchPayload;   // web_search → rich results card (favicons/titles/domains)
}

// ── DB-query events (db_query capability, nested under a parent step) ─────────

export interface DbStepEvent {
  id: string;
  question?: string;
  connection_ids?: string[];
  status: 'running' | 'completed' | 'failed' | 'awaiting_confirmation';
}

export interface DbSubstepEvent {
  parent: string;
  event: { type: string; data: unknown };   // a raw DBAgent event (sql, results, …)
}

export interface DbVerificationEvent {
  parent: string;
  verdict: 'verified' | 'warn';
  label: string;        // "✓ Verified" | "⚠️ Needs review"
  checks: string[];
}

// ── Human-in-the-loop confirmation (confirm-in-loop pause) ───────────────────

export interface ConfirmationRequiredEvent {
  run_id: string;                 // resume token for POST /agent/confirm
  kind: 'db' | 'mcp';
  summary: string;                // human-readable one-liner
  sql?: string | null;            // db writes
  operation?: string | null;
  risk_level?: string | null;
  confirmation_id?: string | null;
  provider?: string;              // mcp writes
  action?: string;
  params?: Record<string, unknown>;
  safety?: string;
}

/** Terminal payload of a website→table scrape: the result card's data. */
export interface ScrapeResultEvent {
  ok: boolean;
  url: string;
  error?: string;
  host?: string;
  pages?: number;
  rows?: number;
  columns?: string[];
  preview?: Record<string, unknown>[];
  csv_path?: string;
  xlsx_path?: string | null;
  connection_id?: string | null;
  used_fallback?: boolean;
  elapsed_ms?: number;
}

export type AgentStreamEvent =
  | { type: 'thinking'; data: ThinkingEvent }
  | { type: 'scrape_result'; data: ScrapeResultEvent }
  | { type: 'iteration'; data: { n: number; max: number } }
  | { type: 'action'; data: ActionEvent }
  | { type: 'db_step'; data: DbStepEvent }
  | { type: 'db_substep'; data: DbSubstepEvent }
  | { type: 'db_verification'; data: DbVerificationEvent }
  | { type: 'confirmation_required'; data: ConfirmationRequiredEvent }
  | { type: 'clarify'; data: { question: string; options: string[] } }
  | { type: 'answer_delta'; data: string }
  | { type: 'answer'; data: string }
  | { type: 'done'; data: { iterations: number; achieved: boolean; needs_input?: boolean; awaiting_confirmation?: boolean } }
  | { type: 'error'; data: string };

/** Read an SSE response body, parsing each `data:` line and firing onEvent. */
async function consumeSSE(
  res: Response,
  onEvent: (event: AgentStreamEvent) => void,
): Promise<void> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error((err as { detail?: string }).detail || `HTTP ${res.status}`);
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
}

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
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(req),
    signal,
  });
  await consumeSSE(res, onEvent);
};

export interface AgentConfirmRequest {
  run_id: string;
  approved: boolean;
  edited_sql?: string | null;
}

/**
 * Resume a loop that paused at a `confirmation_required` event. Executes (or
 * cancels) the held action and streams the REST of the reasoning timeline —
 * same event shape as runAgentStream, fed into the same assistant message.
 */
export const resumeAgentStream = async (
  req: AgentConfirmRequest,
  onEvent: (event: AgentStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> => {
  const res = await fetch(`${API_BASE}/agent/confirm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(req),
    signal,
  });
  await consumeSSE(res, onEvent);
};

export const getPending = async (): Promise<PendingConfirmation[]> => {
  const { data } = await client.get<{ pending: PendingConfirmation[] }>('/mcp/pending');
  return data.pending || [];
};

export const confirmPending = (executionId: string) =>
  client.post(`/mcp/confirm/${encodeURIComponent(executionId)}`);

export const cancelPending = (executionId: string) =>
  client.post(`/mcp/cancel/${encodeURIComponent(executionId)}`);
