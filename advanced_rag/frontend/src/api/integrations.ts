/**
 * Integrations API — client calls for OAuth and MCP endpoints.
 */

import client from './client';

// ── Types ───────────────────────────────────────────────────────────────────

export interface ConnectResponse {
  consent_url: string;
  provider: string;
  message: string;
}

export interface ConnectionStatus {
  provider: string;
  email: string;
  connected: boolean;
  is_expired: boolean;
  user_id: string;   // actual stored key — pass this to disconnect, not email
}

export interface MCPAction {
  provider: string;
  action: string;
  description: string;
  safety: string;
  params: Record<string, unknown>;
}

export interface MCPExecuteRequest {
  provider: string;
  action: string;
  params: Record<string, unknown>;
  user_id: string;
}

export interface MCPExecuteResponse {
  execution_id: string;
  success: boolean;
  provider: string;
  action: string;
  data: unknown;
  error: string | null;
  elapsed_ms: number;
}

export interface PendingConfirmation {
  execution_id: string;
  provider: string;
  action: string;
  params: Record<string, unknown>;
  description: string;
  safety_level: string;
  created_at: number;
  is_pending: boolean;
  confirmed: boolean | null;
}

// ── OAuth ───────────────────────────────────────────────────────────────────

export const connectProvider = (provider: string) =>
  client.post<ConnectResponse>(`/integrations/connect/${provider}`);

export const getConnectionStatus = (userId?: string) =>
  client.get<{ connections: ConnectionStatus[] }>('/integrations/status', {
    params: userId ? { user_id: userId } : {},
  });

export const disconnectProvider = (provider: string, userId: string) =>
  client.delete(`/integrations/disconnect/${provider}`, {
    params: { user_id: userId },
  });

// ── MCP Actions ─────────────────────────────────────────────────────────────

export const listMCPActions = (provider?: string) =>
  client.get<{ actions: MCPAction[] }>('/mcp/actions', {
    params: provider ? { provider } : {},
  });

export const executeMCPAction = (req: MCPExecuteRequest) =>
  client.post<MCPExecuteResponse>('/mcp/execute', req);

export const getPendingConfirmations = () =>
  client.get<{ pending: PendingConfirmation[] }>('/mcp/pending');

export const confirmAction = (executionId: string) =>
  client.post(`/mcp/confirm/${executionId}`);

export const cancelAction = (executionId: string) =>
  client.post(`/mcp/cancel/${executionId}`);

export const getMCPHistory = (userId: string, limit = 20) =>
  client.get('/mcp/history', { params: { user_id: userId, limit } });
