import client, { API_BASE, authHeaders } from './client';
import type {
  ChatSession,
  ChatSessionCreate,
  ChatSessionListResponse,
  ChatHistoryResponse,
  ChatQueryRequest,
} from '@/types/chat';
import type { RAGResponse } from '@/types/query';

export const chatApi = {
  createSession: async (req: ChatSessionCreate) => {
    const { data } = await client.post<ChatSession>('/chat/sessions', req);
    return data;
  },

  listSessions: async (page = 1, pageSize = 20) => {
    const { data } = await client.get<ChatSessionListResponse>('/chat/sessions', {
      params: { page, page_size: pageSize },
    });
    return data;
  },

  getHistory: async (sessionId: string) => {
    const { data } = await client.get<ChatHistoryResponse>(
      `/chat/sessions/${sessionId}`,
    );
    return data;
  },

  deleteSession: async (sessionId: string) => {
    const { data } = await client.delete(`/chat/sessions/${sessionId}`);
    return data;
  },

  sendMessage: async (sessionId: string, req: ChatQueryRequest) => {
    const { data } = await client.post<RAGResponse>(
      `/chat/sessions/${sessionId}/messages`,
      req,
    );
    return data;
  },

  /**
   * Send a message via SSE streaming.
   * Returns the raw Response so the caller can read the event stream.
   */
  sendMessageStream: (
    sessionId: string,
    req: ChatQueryRequest,
    signal?: AbortSignal,
  ): Promise<Response> => {
    const url = `${API_BASE}/chat/sessions/${sessionId}/messages/stream`;
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(req),
      signal,
    });
  },
};
