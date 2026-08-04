/**
 * useAgentStore — persistent chat-session history for the Agent page.
 *
 * Sessions are now stored in the backend SQLite database (via the
 * /agent/sessions API) instead of browser localStorage.  This means the same
 * history is visible across every Chrome profile / browser that connects to
 * the same backend.
 *
 * The store keeps an in-memory cache of the session list and the active
 * session's messages.  It syncs to the backend on create / save / delete.
 */

import { create } from 'zustand';
import { parseUtc } from '@/utils/formatters';
import type { ThinkingEvent, ActionEvent, ScrapeResultEvent } from '@/api/agent';
import type { ChartSpec, TrustReport } from '@/stores/useDatabaseStore';
import {
  agentSessionsApi,
  type AgentMessagePayload,
} from '@/api/agentSessions';

export interface DbResultPreview {
  columns?: unknown[];
  rows?: unknown[][];
  row_count?: number;
}

export interface DbTimelineItem {
  kind: 'db';
  id: string;
  question?: string;
  status: 'running' | 'completed' | 'failed' | 'awaiting_confirmation';
  sql?: string;
  results?: DbResultPreview | null;
  chart?: ChartSpec | null;
  verification?: { verdict: string; label: string; checks: string[] } | null;
  trust?: TrustReport | null;   // rich verify-before-answer report (supersedes the chip)
}

export type TimelineItem =
  | ({ kind: 'thinking' } & ThinkingEvent)
  | ({ kind: 'action' } & ActionEvent)
  | DbTimelineItem;

// A single verified dashboard panel (one chart + its rows) — SAVED into history so reopening
// a past dashboard replays the panels instead of re-streaming them through the LLM (token burn).
export interface DashboardPanel {
  title: string;
  sql: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  chart: ChartSpec;
  answer?: string;
}

export interface AgentMessage {
  role: 'user' | 'assistant';
  content: string;
  timeline?: TimelineItem[];
  streaming?: boolean;
  achieved?: boolean;
  error?: string;
  options?: string[];   // clarify choices — clickable to continue
  // Whole-database dashboard request → renders <FullDashboard/> instead of a text answer.
  // autoSlack: the user asked to send it to Slack → open the Slack send modal when ready.
  // panels: the built result, persisted so reopening from History does NOT regenerate (no LLM).
  dashboard?: {
    connectionId: string; connectionName?: string; goal: string; autoSlack?: boolean;
    panels?: DashboardPanel[];
  };
  // Website→table scrape result → renders <ScrapeResultCard/> above the answer text.
  scrape?: ScrapeResultEvent;
}

export interface ChatSession {
  id: string;
  title: string;
  messages: AgentMessage[];
  createdAt: number;
  updatedAt: number;
}

const MAX_SESSIONS = 50;

// How many DB-result rows to KEEP when persisting per query. The live/in-memory copy
// stays full (so CSV export + the current chart use every row); we only trim what gets
// written to the backend, so a query returning thousands of rows doesn't bloat the DB
// and slow down loads. Older sessions reopen capped.
const PERSIST_ROW_CAP = 60;

/** Strip heavy result rows before sending to backend. */
function trimMessagesForPersist(messages: AgentMessage[]): AgentMessagePayload[] {
  return messages.map((m) => {
    // Build extras from the rich fields
    const extras: Record<string, unknown> = {};
    let hasExtras = false;

    if (m.timeline && m.timeline.length > 0) {
      // Trim DB result rows
      extras.timeline = m.timeline.map((it) => {
        if (it.kind === 'db' && it.results?.rows && it.results.rows.length > PERSIST_ROW_CAP) {
          return { ...it, results: { ...it.results, rows: it.results.rows.slice(0, PERSIST_ROW_CAP) } };
        }
        return it;
      });
      hasExtras = true;
    }
    if (m.dashboard) {
      const dash = { ...m.dashboard };
      if (dash.panels?.length) {
        dash.panels = dash.panels.map((p) =>
          p.rows.length > PERSIST_ROW_CAP ? { ...p, rows: p.rows.slice(0, PERSIST_ROW_CAP) } : p);
      }
      extras.dashboard = dash;
      hasExtras = true;
    }
    if (m.options) { extras.options = m.options; hasExtras = true; }
    if (m.achieved !== undefined) { extras.achieved = m.achieved; hasExtras = true; }
    if (m.error) { extras.error = m.error; hasExtras = true; }

    return {
      role: m.role,
      content: m.content || '',
      extras: hasExtras ? extras : null,
    };
  });
}

/** Convert backend messages back into rich AgentMessage objects. */
function hydrateMessages(
  msgs: { role: string; content: string; extras?: Record<string, unknown> | null }[],
): AgentMessage[] {
  return msgs.map((m) => {
    const base: AgentMessage = {
      role: m.role as 'user' | 'assistant',
      content: m.content,
    };
    if (m.extras) {
      if (m.extras.timeline) base.timeline = m.extras.timeline as TimelineItem[];
      if (m.extras.dashboard) base.dashboard = m.extras.dashboard as AgentMessage['dashboard'];
      if (m.extras.options) base.options = m.extras.options as string[];
      if (m.extras.achieved !== undefined) base.achieved = m.extras.achieved as boolean;
      if (m.extras.error) base.error = m.extras.error as string;
    }
    return base;
  });
}

// Claude tier the user picked for a chat session. 'auto' lets the backend pick
// Haiku (fast) for simple questions and Opus (deep) for complex ones per question.
export type ModelMode = 'opus' | 'sonnet' | 'haiku' | 'auto';

const MODEL_MODES: readonly ModelMode[] = ['opus', 'sonnet', 'haiku', 'auto'];

/** Coerce a persisted value to a live tier.
 *  Selections are persisted, so a tier that has since been removed (e.g. 'glm')
 *  rehydrates as a dead string and would be sent to a backend that no longer
 *  routes it. Anything unrecognized falls back to 'auto'. */
export function coerceModelMode(v: unknown): ModelMode {
  return MODEL_MODES.includes(v as ModelMode) ? (v as ModelMode) : 'auto';
}

interface AgentStore {
  sessions: ChatSession[];
  activeId: string | null;
  loaded: boolean;           // true once the initial fetch from backend is done
  // Per-session model tier selection (in-memory UI preference; defaults to 'auto').
  modelModeById: Record<string, ModelMode>;

  // Sync actions (update in-memory state immediately)
  newSession: (title?: string) => string;      // create + activate, returns id
  setActive: (id: string | null) => void;
  saveMessages: (id: string, messages: AgentMessage[]) => void;
  renameSession: (id: string, title: string) => void;
  deleteSession: (id: string) => void;
  setModelMode: (id: string, mode: ModelMode) => void;
  clearAll: () => void;

  // Async actions (backend sync)
  fetchSessions: () => Promise<void>;
  fetchSessionMessages: (id: string) => Promise<AgentMessage[]>;
}

const genId = () =>
  `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

export const useAgentStore = create<AgentStore>()(
  (set, get) => ({
    sessions: [],
    activeId: null,
    loaded: false,
    modelModeById: {},

    // ── Fetch sessions from backend ────────────────────────────────────
    fetchSessions: async () => {
      try {
        const res = await agentSessionsApi.list(1, MAX_SESSIONS);
        const sessions: ChatSession[] = res.sessions.map((s) => ({
          id: s.id,
          title: s.title,
          messages: [],  // messages loaded lazily when session is opened
          // parseUtc, not new Date(): the API sends NAIVE UTC ("2026-08-04T14:32:55…"),
          // which new Date() interprets as LOCAL time. Every History timestamp was
          // therefore shifted by the viewer's UTC offset (+5:30 → a chat from a minute
          // ago showed as "5h ago").
          createdAt: parseUtc(s.created_at).getTime(),
          updatedAt: parseUtc(s.updated_at).getTime(),
        }));
        set({ sessions, loaded: true });
      } catch (err) {
        console.error('Failed to fetch agent sessions:', err);
        set({ loaded: true });
      }
    },

    // ── Fetch messages for a specific session ──────────────────────────
    fetchSessionMessages: async (id: string) => {
      try {
        const detail = await agentSessionsApi.get(id);
        const messages = hydrateMessages(detail.messages);
        // Update the in-memory session with the fetched messages
        set((s) => ({
          sessions: s.sessions.map((sess) =>
            sess.id === id ? { ...sess, messages } : sess
          ),
        }));
        return messages;
      } catch (err) {
        console.error('Failed to fetch session messages:', err);
        return [];
      }
    },

    // ── Create a new session ───────────────────────────────────────────
    newSession: (title = 'New chat') => {
      const id = genId();
      const now = Date.now();
      set((s) => ({
        activeId: id,
        sessions: [
          { id, title, messages: [], createdAt: now, updatedAt: now },
          ...s.sessions,
        ].slice(0, MAX_SESSIONS),
      }));

      // Fire-and-forget backend create — but the backend ADOPTS our `id`, so there is
      // NO temp-id→backend-id swap. `id` stays stable everywhere (activeId, the send's
      // session_id, saveMessages, modelModeById), which is what previously broke: a send
      // that raced this create captured a temp id that then went stale, orphaning the
      // conversation + per-session state. save_messages also upserts, so even if this
      // create is slow or lost, a completed turn is never dropped.
      agentSessionsApi.create(title, '', id).catch((err) => {
        console.error('Failed to create agent session in backend:', err);
      });

      return id;
    },

    setActive: (id) => set({ activeId: id }),

    // ── Per-session model tier (Opus / Haiku / Auto) ───────────────────
    setModelMode: (id, mode) =>
      set((s) => ({ modelModeById: { ...s.modelModeById, [id]: mode } })),

    // ── Save messages (called at end of each turn) ─────────────────────
    saveMessages: (id, messages) => {
      set((s) => {
        const idx = s.sessions.findIndex((x) => x.id === id);
        if (idx === -1) return s;
        const sessions = [...s.sessions];
        // Derive a title from the first user message if still default.
        const firstUser = messages.find((m) => m.role === 'user');
        const title =
          sessions[idx].title === 'New chat' && firstUser
            ? firstUser.content.slice(0, 60)
            : sessions[idx].title;
        // Strip the transient `streaming` flag before persisting.
        const clean = messages.map((m) => {
          const c = { ...m };
          delete c.streaming;
          return c;
        });
        sessions[idx] = { ...sessions[idx], title, messages: clean, updatedAt: Date.now() };
        // Keep most-recently-updated first.
        sessions.sort((a, b) => b.updatedAt - a.updatedAt);
        return { sessions };
      });

      // Fire-and-forget backend save
      const payloads = trimMessagesForPersist(messages);
      agentSessionsApi.saveMessages(id, payloads).catch((err) => {
        console.error('Failed to save agent messages to backend:', err);
      });
    },

    renameSession: (id, title) => {
      set((s) => ({
        sessions: s.sessions.map((x) => (x.id === id ? { ...x, title } : x)),
      }));
      // Fire-and-forget backend update
      agentSessionsApi.update(id, title).catch((err) => {
        console.error('Failed to rename agent session in backend:', err);
      });
    },

    deleteSession: (id) => {
      set((s) => ({
        sessions: s.sessions.filter((x) => x.id !== id),
        activeId: s.activeId === id ? null : s.activeId,
      }));
      // Fire-and-forget backend delete
      agentSessionsApi.delete(id).catch((err) => {
        console.error('Failed to delete agent session from backend:', err);
      });
    },

    clearAll: () => {
      const { sessions } = get();
      set({ sessions: [], activeId: null });
      // Delete all sessions from backend
      for (const s of sessions) {
        agentSessionsApi.delete(s.id).catch(() => {});
      }
    },
  }),
);
