/**
 * MCP Chat API — client for the natural language integration chat.
 */

import client from './client';

// ── Types ───────────────────────────────────────────────────────────────────

export interface MCPChatMessage {
  role: 'user' | 'assistant';
  content: string;
  provider?: string | null;
  action?: string | null;
  rawData?: unknown;
  safety?: string | null;
  requiresConfirmation?: boolean;
  executionId?: string | null;
  elapsedMs?: number;
}

export interface MCPChatApiResponse {
  reply: string;
  provider: string | null;
  action: string | null;
  raw_data: unknown;
  safety: string | null;
  requires_confirmation: boolean;
  execution_id: string | null;
  elapsed_ms: number;
}

export interface MCPChatConfirmRequest {
  provider: string;
  action: string;
  params: Record<string, unknown>;
  user_id: string;
}

// ── API Calls ───────────────────────────────────────────────────────────────

export const sendMCPChat = async (
  message: string,
  userId: string,
  history: { role: string; content: string }[] = [],
) => {
  const { data } = await client.post<MCPChatApiResponse>('/mcp/chat', {
    message,
    user_id: userId,
    history,
  });
  return data;
};

export const confirmMCPAction = async (req: MCPChatConfirmRequest) => {
  const { data } = await client.post<MCPChatApiResponse>('/mcp/chat/confirm', req);
  return data;
};
