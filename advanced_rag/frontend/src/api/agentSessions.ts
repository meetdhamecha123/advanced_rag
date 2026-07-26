/**
 * agentSessions — API client for persistent agent chat sessions (SQLite-backed).
 *
 * Replaces the old localStorage persistence so history is shared across
 * every browser / Chrome profile that connects to this backend.
 */

import client from './client';

// ── Types ────────────────────────────────────────────────────────────────────

export interface AgentSessionSummary {
  id: string;
  title: string;
  user_id: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface AgentSessionListResponse {
  total: number;
  page: number;
  page_size: number;
  sessions: AgentSessionSummary[];
}

export interface AgentMessagePayload {
  role: 'user' | 'assistant';
  content: string;
  extras?: Record<string, unknown> | null;
}

export interface AgentMessageResponse {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  extras?: Record<string, unknown> | null;
  created_at: string;
}

export interface AgentSessionDetail {
  id: string;
  title: string;
  user_id: string;
  created_at: string;
  updated_at: string;
  messages: AgentMessageResponse[];
}

// ── API calls ────────────────────────────────────────────────────────────────

export const agentSessionsApi = {
  // `id` lets the client own the session id so the backend adopts it (no temp-id swap).
  create: async (title = 'New chat', userId = '', id?: string) => {
    const { data } = await client.post<AgentSessionSummary>(
      '/agent/sessions',
      { id, title, user_id: userId },
    );
    return data;
  },

  list: async (page = 1, pageSize = 50) => {
    const { data } = await client.get<AgentSessionListResponse>(
      '/agent/sessions',
      { params: { page, page_size: pageSize } },
    );
    return data;
  },

  get: async (sessionId: string) => {
    const { data } = await client.get<AgentSessionDetail>(
      `/agent/sessions/${sessionId}`,
    );
    return data;
  },

  update: async (sessionId: string, title: string) => {
    const { data } = await client.put<AgentSessionSummary>(
      `/agent/sessions/${sessionId}`,
      { title },
    );
    return data;
  },

  delete: async (sessionId: string) => {
    const { data } = await client.delete(`/agent/sessions/${sessionId}`);
    return data;
  },

  saveMessages: async (sessionId: string, messages: AgentMessagePayload[]) => {
    const { data } = await client.post(
      `/agent/sessions/${sessionId}/messages`,
      { messages },
    );
    return data;
  },
};
