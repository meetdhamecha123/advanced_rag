/**
 * useDatabaseStore — Zustand store for Database Viewer page state.
 * Supports multi-select connections, chat messages, and active table browsing.
 */

import { create } from 'zustand';
import type { SchemaResponse, QueryResultResponse } from '@/api/database';

// ── Chat message types ──────────────────────────────────────────────────────
export interface ThinkingStep {
  agent: string;
  step: string;
  icon: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sql?: string;
  results?: {
    columns: string[];
    rows: unknown[][];
    row_count: number;
    execution_time_ms?: number;
  };
  thinking?: ThinkingStep[];
  timestamp: number;
  loading?: boolean;
  error?: string;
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
  clearChat: () => void;
  chatLoading: boolean;
  setChatLoading: (v: boolean) => void;

  // ── Panel mode (SQL vs Chat) ─────────────────────────────────────────────
  rightPanelMode: 'sql' | 'chat';
  setRightPanelMode: (mode: 'sql' | 'chat') => void;

  // ── Connection dialog ────────────────────────────────────────────────────
  connectionDialogOpen: boolean;
  setConnectionDialogOpen: (v: boolean) => void;
}

export const useDatabaseStore = create<DatabaseStore>((set) => ({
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
  clearChat: () => set({ chatMessages: [] }),
  chatLoading: false,
  setChatLoading: (v) => set({ chatLoading: v }),

  rightPanelMode: 'chat',
  setRightPanelMode: (mode) => set({ rightPanelMode: mode }),

  connectionDialogOpen: false,
  setConnectionDialogOpen: (v) => set({ connectionDialogOpen: v }),
}));
