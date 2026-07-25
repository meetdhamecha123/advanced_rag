/**
 * useDatabaseStore — Zustand store for Database Viewer page state.
 * Supports multi-select connections, chat messages, and active table browsing.
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { SchemaResponse, QueryResultResponse } from '@/api/database';

// ── Chat message types ──────────────────────────────────────────────────────
export interface ThinkingStep {
  agent: string;
  step: string;
  icon: string;
}

export interface IntentData {
  intent: string;       // READ, DML, DDL, ADMIN
  operation: string;    // SELECT, INSERT, UPDATE, DELETE, etc.
  risk_level: string;   // safe, low, medium, high, critical
  summary: string;
  requires_confirmation: boolean;
}

export interface SafetyAnalysisData {
  operation: string;
  target_tables: string[];
  risk_level: string;
  estimated_affected_rows: number | null;
  warnings: string[];
  is_safe: boolean;
}

// F4 — dynamic chart recommendation spec streamed from the backend.
export type ChartType =
  | 'bar' | 'line' | 'area' | 'pie' | 'doughnut'
  | 'scatter' | 'histogram' | 'kpi' | 'table' | 'none';

export interface ChartSpec {
  type: ChartType;
  x: string | null;
  y: string[];
  series: string | null;
  title: string;
  reason: string;
  options: ChartType[];
  hide_table: boolean;
  // Chart-critic output: why a proposed chart type was changed to a more honest one.
  warnings?: string[];
  critic?: string;
}

// F5 — cross-table value locator results.
export interface LocateGroup {
  table: string;
  connection_id: string;
  columns: string[];
  rowcount: number;
  result: { columns: string[]; rows: unknown[][]; row_count: number };
}

export interface LocateData {
  value: string;
  mode: string;
  groups: LocateGroup[];
  tables_searched: number;
  total_matches: number;
  truncated: boolean;
}

// Trust layer — verify-before-answer verdict attached to a read result.
export interface TrustRows {
  columns: string[];
  rows: unknown[][];
}
export interface TrustCheck {
  name: string;
  status: 'pass' | 'warn' | 'fail';
  reason: string;
  rows?: TrustRows;
  meta?: Record<string, unknown>;
}
export interface TrustReport {
  verdict: 'verified' | 'caveats' | 'distrust';
  headline: string;
  checks: TrustCheck[];
  caveats: string[];
  reconciliation?: Record<string, unknown> | null;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sql?: string;
  trust?: TrustReport;
  results?: {
    columns: string[];
    rows: unknown[][];
    row_count: number;
    execution_time_ms?: number;
    is_write?: boolean;
    affected_rows?: number;
    write_operation?: string;
  };
  thinking?: ThinkingStep[];
  timestamp: number;
  loading?: boolean;
  error?: string;
  // F4 — dynamic visualization spec for the result (rendered as a chart/table toggle).
  chart?: ChartSpec;
  // F5 — cross-table value locator hits.
  locate?: LocateData;
  // Intent & Confirmation workflow
  intent?: IntentData;
  safety_analysis?: SafetyAnalysisData;
  confirmation_id?: string;
  confirmation_status?: 'pending' | 'approved' | 'rejected' | 'editing';
  editable_sql?: string;
  requires_typed_confirmation?: boolean;
}

interface DatabaseStore {
  // ── Connections ─────────────────────────────────────────────────────────
  connections: { id: string; name: string; connector_type: string }[];
  setConnections: (conns: { id: string; name: string; connector_type: string }[]) => void;

  // Multi-select (checkboxes)
  selectedConnectionIds: string[];
  toggleConnection: (id: string) => void;
  selectConnection: (id: string) => void;
  deselectAllConnections: () => void;

  // Active connection (for table browsing)
  activeConnectionId: string | null;
  setActiveConnection: (id: string | null) => void;

  // ── Schema ───────────────────────────────────────────────────────────────
  schemas: Record<string, SchemaResponse>;
  setSchema: (connId: string, schema: SchemaResponse) => void;
  clearSchemas: () => void;

  // ── Active Table ─────────────────────────────────────────────────────────
  activeTable: string | null;
  setActiveTable: (table: string | null) => void;

  // ── Table Data (for the DataGrid) ────────────────────────────────────────
  tableData: QueryResultResponse | null;
  setTableData: (data: QueryResultResponse | null) => void;
  tableLoading: boolean;
  setTableLoading: (v: boolean) => void;

  // ── Query Panel (raw SQL) ────────────────────────────────────────────────
  queryText: string;
  setQueryText: (q: string) => void;
  queryResult: QueryResultResponse | null;
  setQueryResult: (r: QueryResultResponse | null) => void;
  queryLoading: boolean;
  setQueryLoading: (v: boolean) => void;
  queryError: string | null;
  setQueryError: (e: string | null) => void;

  // ── NL Chat ──────────────────────────────────────────────────────────────
  chatMessages: ChatMessage[];
  addChatMessage: (msg: ChatMessage) => void;
  updateLastMessage: (update: Partial<ChatMessage>) => void;
  updateMessageById: (id: string, update: Partial<ChatMessage>) => void;
  clearChat: () => void;
  chatLoading: boolean;
  setChatLoading: (v: boolean) => void;
  // Confirmation actions
  confirmExecution: (msgId: string) => void;
  rejectExecution: (msgId: string) => void;
  editSql: (msgId: string, sql: string) => void;

  // ── Panel mode (SQL vs Chat) ─────────────────────────────────────────────
  rightPanelMode: 'sql' | 'chat';
  setRightPanelMode: (mode: 'sql' | 'chat') => void;

  // ── Connection dialog ────────────────────────────────────────────────────
  connectionDialogOpen: boolean;
  setConnectionDialogOpen: (v: boolean) => void;
}

export const useDatabaseStore = create<DatabaseStore>()(
  persist(
    (set) => ({
  connections: [],
  setConnections: (conns) => set({ connections: conns }),

  selectedConnectionIds: [],
  toggleConnection: (id) => set((s) => {
    const selected = s.selectedConnectionIds.includes(id)
      ? s.selectedConnectionIds.filter((x) => x !== id)
      : [...s.selectedConnectionIds, id];
    return { selectedConnectionIds: selected };
  }),
  selectConnection: (id) => set((s) => ({
    selectedConnectionIds: s.selectedConnectionIds.includes(id)
      ? s.selectedConnectionIds
      : [...s.selectedConnectionIds, id],
    activeConnectionId: id,
  })),
  deselectAllConnections: () => set({ selectedConnectionIds: [] }),

  activeConnectionId: null,
  setActiveConnection: (id) => set({ activeConnectionId: id, activeTable: null, tableData: null }),

  schemas: {},
  setSchema: (connId, schema) => set((s) => ({ schemas: { ...s.schemas, [connId]: schema } })),
  clearSchemas: () => set({ schemas: {} }),

  activeTable: null,
  setActiveTable: (table) => set({ activeTable: table, tableData: null }),

  tableData: null,
  setTableData: (data) => set({ tableData: data }),
  tableLoading: false,
  setTableLoading: (v) => set({ tableLoading: v }),

  queryText: '',
  setQueryText: (q) => set({ queryText: q }),
  queryResult: null,
  setQueryResult: (r) => set({ queryResult: r }),
  queryLoading: false,
  setQueryLoading: (v) => set({ queryLoading: v }),
  queryError: null,
  setQueryError: (e) => set({ queryError: e }),

  chatMessages: [],
  addChatMessage: (msg) => set((s) => ({ chatMessages: [...s.chatMessages, msg] })),
  updateLastMessage: (update) => set((s) => {
    const msgs = [...s.chatMessages];
    if (msgs.length > 0) {
      msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], ...update };
    }
    return { chatMessages: msgs };
  }),
  updateMessageById: (id, update) => set((s) => ({
    chatMessages: s.chatMessages.map((m) =>
      m.id === id ? { ...m, ...update } : m
    ),
  })),
  clearChat: () => set({ chatMessages: [] }),
  chatLoading: false,
  setChatLoading: (v) => set({ chatLoading: v }),

  confirmExecution: (msgId) => set((s) => ({
    chatMessages: s.chatMessages.map((m) =>
      m.id === msgId ? { ...m, confirmation_status: 'approved' as const } : m
    ),
  })),
  rejectExecution: (msgId) => set((s) => ({
    chatMessages: s.chatMessages.map((m) =>
      m.id === msgId ? { ...m, confirmation_status: 'rejected' as const } : m
    ),
  })),
  editSql: (msgId, sql) => set((s) => ({
    chatMessages: s.chatMessages.map((m) =>
      m.id === msgId ? { ...m, editable_sql: sql, confirmation_status: 'editing' as const } : m
    ),
  })),

  rightPanelMode: 'chat',
  setRightPanelMode: (mode) => set({ rightPanelMode: mode }),

  connectionDialogOpen: false,
  setConnectionDialogOpen: (v) => set({ connectionDialogOpen: v }),
    }),
    {
      // Remember the workspace across refreshes: which DBs are checked, the active
      // connection, and the open table. Fetched data (tableData/schemas/chat) is NOT
      // persisted — DataGrid re-fetches it when the active table rehydrates.
      name: 'db-workspace',
      partialize: (s) => ({
        selectedConnectionIds: s.selectedConnectionIds,
        activeConnectionId: s.activeConnectionId,
        activeTable: s.activeTable,
      }),
    },
  ),
);
