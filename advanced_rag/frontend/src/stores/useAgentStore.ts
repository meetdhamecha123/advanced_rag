/**
 * useAgentStore — persistent chat-session history for the Agent page.
 *
 * Sessions (and their reasoning timelines) are persisted to localStorage so the
 * conversation history survives reloads. Live streaming is kept in component
 * state and committed here once a turn completes, so we don't thrash storage on
 * every SSE event.
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { ThinkingEvent, ActionEvent } from '@/api/agent';
import type { ChartSpec } from '@/stores/useDatabaseStore';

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
}

export type TimelineItem =
  | ({ kind: 'thinking' } & ThinkingEvent)
  | ({ kind: 'action' } & ActionEvent)
  | DbTimelineItem;

export interface AgentMessage {
  role: 'user' | 'assistant';
  content: string;
  timeline?: TimelineItem[];
  streaming?: boolean;
  achieved?: boolean;
  error?: string;
  options?: string[];   // clarify choices — clickable to continue
}

export interface ChatSession {
  id: string;
  title: string;
  messages: AgentMessage[];
  createdAt: number;
  updatedAt: number;
}

const MAX_SESSIONS = 50;

interface AgentStore {
  sessions: ChatSession[];
  activeId: string | null;

  newSession: (title?: string) => string;      // create + activate, returns id
  setActive: (id: string | null) => void;
  saveMessages: (id: string, messages: AgentMessage[]) => void;
  renameSession: (id: string, title: string) => void;
  deleteSession: (id: string) => void;
  clearAll: () => void;
}

const genId = () =>
  `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

export const useAgentStore = create<AgentStore>()(
  persist(
    (set) => ({
      sessions: [],
      activeId: null,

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
        return id;
      },

      setActive: (id) => set({ activeId: id }),

      saveMessages: (id, messages) =>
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
        }),

      renameSession: (id, title) =>
        set((s) => ({
          sessions: s.sessions.map((x) => (x.id === id ? { ...x, title } : x)),
        })),

      deleteSession: (id) =>
        set((s) => ({
          sessions: s.sessions.filter((x) => x.id !== id),
          activeId: s.activeId === id ? null : s.activeId,
        })),

      clearAll: () => set({ sessions: [], activeId: null }),
    }),
    { name: 'rag-agent-sessions' },
  ),
);
