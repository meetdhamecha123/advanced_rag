import client from './client';

// A single failed MCP action (from GET /mcp/failures).
export interface McpFailure {
  execution_id: string;
  provider: string | null;
  action: string | null;
  params: Record<string, unknown> | null;
  error: string | null;
  prompt: string | null;
  created_at: string;
}

export interface McpFailuresResponse {
  failures: McpFailure[];
  // "provider.action" -> count, most-frequent first.
  summary: Record<string, number>;
}

export const mcpApi = {
  getFailures: async (limit = 50): Promise<McpFailuresResponse> => {
    const { data } = await client.get('/mcp/failures', { params: { limit } });
    return data;
  },
};
