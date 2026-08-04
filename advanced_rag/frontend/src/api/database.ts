/**
 * database.ts — API client for /api/v1/db/* endpoints (Phase 4 backend)
 */

import { API_BASE, authHeaders, withApiKey } from './client';

export interface ConnectionCreateRequest {
  name: string;
  connector_type: string;
  file_path?: string;
  host?: string;
  port?: number;
  database?: string;
  username?: string;
  password?: string;
  ssl?: boolean;
}

export interface ConnectionResponse {
  id: string;
  name: string;
  connector_type: string;
  created_at: string;
  file_path?: string;
  host?: string;
  port?: number;
  database?: string;
  username?: string;
  ssl: boolean;
  is_active: boolean;
}

export interface ColumnSchema {
  name: string;
  data_type: string;
  nullable: boolean;
  is_primary_key: boolean;
  default_value?: string;
  foreign_key?: string;
}

export interface TableSchema {
  name: string;
  columns: ColumnSchema[];
  row_count?: number;
}

export interface SchemaResponse {
  connection_id: string;
  database_name?: string;
  connector_type?: string;
  tables: TableSchema[];
}

export interface QueryResultResponse {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  total_rows?: number;
  execution_time_ms: number;
  query: string;
  page: number;
  page_size: number;
}

export interface HistoryItem {
  id: number;
  session_id: string | null;
  connection_id: string | null;
  question: string;
  sql: string;
  status: string;
  rows_returned: number | null;
  intent: string | null;
  operation: string | null;
  execution_time_ms: number | null;
  timestamp: string;
}

/** A governed metric definition — the authoritative SQL for a business term. */
export interface CertifiedMetric {
  connection_id: string;
  name: string;
  sql_expr: string;
  base_table?: string;
  joins?: string;
  filters?: string;       // required filters — omitting them silently changes the number
  grain?: string;         // what one row means — the fan-out/double-count guard
  synonyms?: string;      // comma-separated
  description?: string;
  updated_at?: string;
}

export type CertifiedMetricInput = Omit<CertifiedMetric, 'connection_id' | 'updated_at'>;

/** One question→expected-result pair in the accuracy suite. */
export interface EvalCase {
  id: number;
  connection_id: string;
  question: string;
  expected_sql?: string;
  expected_value?: string;
  tags?: string;
  created_at?: string;
}

export type EvalCaseInput = {
  question: string;
  expected_sql?: string;
  expected_value?: string;
  tags?: string;
};

export interface EvalRun {
  id: number;
  connection_id: string;
  label: string;
  total: number;
  passed: number;
  failed: number;
  errored: number;
  accuracy: number;
  created_at: string;
}

export interface EvalRunDetail {
  id: number;
  question: string;
  status: 'pass' | 'fail' | 'error';
  reason?: string;
  tags?: string;
  generated_sql?: string;
  expected_sql?: string;
}

export interface EvalRunResult {
  ok: boolean;
  error?: string;
  run_id?: number;
  label?: string;
  total?: number;
  passed?: number;
  failed?: number;
  errored?: number;
  accuracy?: number;
  elapsed_s?: number;
  details?: EvalRunDetail[];
}

async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

export const databaseApi = {
  listConnections: () =>
    apiFetch<{ connections: ConnectionResponse[]; total: number }>('/db/connections'),

  createConnection: (req: ConnectionCreateRequest) =>
    apiFetch<ConnectionResponse>('/db/connections', {
      method: 'POST',
      body: JSON.stringify(req),
    }),

  testConnection: (id: string) =>
    apiFetch<{ success: boolean; message: string }>(`/db/connections/${id}/test`, {
      method: 'POST',
    }),

  deleteConnection: (id: string) =>
    apiFetch<{ message: string }>(`/db/connections/${id}`, { method: 'DELETE' }),

  getSchema: (id: string) =>
    apiFetch<SchemaResponse>(`/db/connections/${id}/schema`),

  // ── Semantic layer / business glossary ──────────────────────────────────
  getGlossary: (id: string) =>
    apiFetch<{ connection_id: string; terms: Record<string, string> }>(`/db/connections/${id}/glossary`),

  upsertGlossaryTerm: (id: string, term: string, definition: string) =>
    apiFetch<{ ok: boolean; term: string }>(`/db/connections/${id}/glossary`, {
      method: 'POST', body: JSON.stringify({ term, definition }),
    }),

  deleteGlossaryTerm: (id: string, term: string) =>
    apiFetch<{ ok: boolean }>(`/db/connections/${id}/glossary/${encodeURIComponent(term)}`, { method: 'DELETE' }),

  generateGlossary: (id: string) =>
    apiFetch<{ ok: boolean; count: number; terms: Record<string, string> }>(
      `/db/connections/${id}/glossary/generate`, { method: 'POST' }),

  // ── Certified metrics (governed semantic layer) ─────────────────────────
  // A glossary term is prose the model still interprets; a certified metric is the
  // authoritative SQL plus the rules that silently break totals (required filters,
  // join path, grain). The agent MUST use these instead of deriving its own.
  getMetrics: (id: string) =>
    apiFetch<{ connection_id: string; metrics: CertifiedMetric[] }>(
      `/db/connections/${id}/metrics`),

  upsertMetric: (id: string, m: CertifiedMetricInput) =>
    apiFetch<{ ok: boolean; name: string }>(`/db/connections/${id}/metrics`, {
      method: 'POST', body: JSON.stringify(m),
    }),

  deleteMetric: (id: string, name: string) =>
    apiFetch<{ ok: boolean }>(
      `/db/connections/${id}/metrics/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  // ── Accuracy benchmark ──────────────────────────────────────────────────
  getEvalCases: (id: string) =>
    apiFetch<{ connection_id: string; cases: EvalCase[] }>(
      `/db/connections/${id}/eval/cases`),

  addEvalCase: (id: string, c: EvalCaseInput) =>
    apiFetch<{ ok: boolean; id: number }>(`/db/connections/${id}/eval/cases`, {
      method: 'POST', body: JSON.stringify(c),
    }),

  deleteEvalCase: (id: string, caseId: number) =>
    apiFetch<{ ok: boolean }>(`/db/connections/${id}/eval/cases/${caseId}`,
      { method: 'DELETE' }),

  runEval: (id: string, label: string) =>
    apiFetch<EvalRunResult>(
      `/db/connections/${id}/eval/run?label=${encodeURIComponent(label)}`,
      { method: 'POST' }),

  getEvalRuns: (id: string, limit = 20) =>
    apiFetch<{ connection_id: string; runs: EvalRun[] }>(
      `/db/connections/${id}/eval/runs?limit=${limit}`),

  getTableData: (
    id: string,
    table: string,
    params: { page?: number; page_size?: number; sort_column?: string; sort_order?: string; filter_expr?: string }
  ) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set('page', String(params.page));
    if (params.page_size) qs.set('page_size', String(params.page_size));
    if (params.sort_column) qs.set('sort_column', params.sort_column);
    if (params.sort_order) qs.set('sort_order', params.sort_order);
    if (params.filter_expr) qs.set('filter_expr', params.filter_expr);
    return apiFetch<QueryResultResponse>(`/db/connections/${id}/tables/${table}/data?${qs}`);
  },

  executeQuery: (req: { connection_id: string; query: string; page?: number; page_size?: number }) =>
    apiFetch<QueryResultResponse>('/db/query', {
      method: 'POST',
      body: JSON.stringify(req),
    }),

  uploadFile: async (file: File, name?: string): Promise<{
    connection_id: string; name: string; connector_type: string;
    tables: TableSchema[]; message: string;
  }> => {
    const form = new FormData();
    form.append('file', file);
    if (name) form.append('name', name);
    const res = await fetch(`${API_BASE}/db/upload`, { method: 'POST', headers: authHeaders(), body: form });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },

  /** Stream NL-to-SQL query via SSE. Returns a ReadableStream of parsed events. */
  nlQueryStream: async (
    question: string,
    connectionIds: string[],
    onEvent: (event: { type: string; data: unknown }) => void,
    sessionId?: string,
  ): Promise<void> => {
    const res = await fetch(`${API_BASE}/db/nl-query/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ question, connection_ids: connectionIds, session_id: sessionId }),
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
            const event = JSON.parse(line.slice(6));
            onEvent(event);
          } catch { /* skip malformed */ }
        }
      }
    }
  },

  /** Whole-database dashboard: LLM plans analytics, streams verified panels via SSE. */
  streamDashboard: async (
    connectionId: string,
    goal: string,
    onEvent: (event: { type: string; [k: string]: unknown }) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const res = await fetch(`${API_BASE}/db/dashboard/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ connection_id: connectionId, goal }),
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
          try { onEvent(JSON.parse(line.slice(6))); } catch { /* keep-alive / malformed */ }
        }
      }
    }
  },

  /** List Slack channels for the send-to-Slack picker. */
  listSlackChannels: async (): Promise<{ channels: { id: string; name: string }[] }> => {
    const res = await fetch(`${API_BASE}/integrations/slack/channels`, { headers: authHeaders() });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },

  /** Upload a client-generated PDF to a Slack channel (mandatory-confirm flow). */
  sendPdfToSlack: async (
    pdf: Blob, channel: string, message: string, filename = 'dashboard.pdf',
  ): Promise<{ ok: boolean; channel: string; filename: string; bytes: number }> => {
    const form = new FormData();
    form.append('file', pdf, filename);
    form.append('channel', channel);
    form.append('message', message);
    const res = await fetch(`${API_BASE}/integrations/slack/send-pdf`, { method: 'POST', headers: authHeaders(), body: form });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },

  /** Send a client-generated PDF via Gmail attachment. */
  sendPdfToGmail: async (
    pdf: Blob, to: string, subject: string, body = '', filename = 'dashboard.pdf',
  ): Promise<{ ok: boolean; to: string; filename: string; bytes: number }> => {
    const form = new FormData();
    form.append('file', pdf, filename);
    form.append('to', to);
    form.append('subject', subject);
    form.append('body', body);
    const res = await fetch(`${API_BASE}/integrations/gmail/send-pdf`, { method: 'POST', headers: authHeaders(), body: form });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },

  /** Non-streaming NL-to-SQL query. */
  nlQuery: (question: string, connectionIds: string[]) =>
    apiFetch<{
      answer: string;
      sql: string;
      results: { columns: string[]; rows: unknown[][]; row_count: number };
      thinking_steps: { agent: string; step: string; icon: string }[];
      execution_time_ms: number;
      intent?: {
        intent: string;
        operation: string;
        risk_level: string;
        summary: string;
        requires_confirmation: boolean;
      };
      confirmation_id?: string;
      requires_confirmation?: boolean;
    }>('/db/nl-query', {
      method: 'POST',
      body: JSON.stringify({ question, connection_ids: connectionIds }),
    }),

  /** F2 — recent persisted query turns for a connection (newest first). */
  getHistory: (connectionId: string, limit = 50) =>
    apiFetch<{ history: HistoryItem[]; total: number }>(
      `/db/history?connection_id=${encodeURIComponent(connectionId)}&limit=${limit}`,
    ),

  /** F3 — direct download URL for a past query's results (CSV / XLSX).
   *  Followed by the browser, so the key goes in the query string (no headers). */
  exportUrl: (queryId: number, connectionId: string, format: 'csv' | 'xlsx') =>
    withApiKey(
      `${API_BASE}/db/export?query_id=${queryId}&connection_id=${encodeURIComponent(connectionId)}&format=${format}`,
    ),

  /** Confirm, cancel, or edit a pending DML/DDL operation. */
  confirmQuery: (
    confirmationId: string,
    action: 'execute' | 'cancel' | 'edit',
    editedSql?: string,
    sql?: string,
    connectionIds?: string[],
    sessionId?: string,
  ) =>
    apiFetch<{
      success: boolean;
      confirmation_id: string;
      action: string;
      results?: QueryResultResponse;
      answer?: string;
      error?: string;
    }>('/db/nl-query/confirm', {
      method: 'POST',
      body: JSON.stringify({
        confirmation_id: confirmationId,
        action,
        edited_sql: editedSql,
        // Echo the SQL + connection so the server can still run it if the
        // in-memory pending confirmation was lost (reload / TTL / other worker).
        sql,
        connection_ids: connectionIds,
        session_id: sessionId,
      }),
    }),
};
