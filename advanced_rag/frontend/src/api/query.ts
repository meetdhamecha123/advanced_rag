import client, { API_BASE, authHeaders } from './client';
import type { QueryRequest, RAGResponse } from '@/types/query';

export const queryApi = {
  query: async (req: QueryRequest) => {
    const { data } = await client.post<RAGResponse>('/query/', req);
    return data;
  },

  /**
   * SSE streaming query. Returns a ReadableStream of text chunks.
   * Caller is responsible for consuming and cleaning up the stream.
   */
  streamQuery: async (req: QueryRequest): Promise<ReadableStream<string>> => {
    const res = await fetch(`${API_BASE}/query/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(req),
    });

    if (!res.ok || !res.body) {
      throw new Error(`Stream request failed: ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();

    return new ReadableStream<string>({
      async pull(controller) {
        const { done, value } = await reader.read();
        if (done) {
          controller.close();
          return;
        }
        const text = decoder.decode(value, { stream: true });
        // SSE format: "data: ...\n\n"
        const lines = text.split('\n');
        for (const line of lines) {
          if (line.startsWith('data: ')) {
            const content = line.slice(6);
            if (content === '[DONE]') {
              controller.close();
              return;
            }
            try {
              const parsed = JSON.parse(content);
              if (typeof parsed.text === 'string') {
                controller.enqueue(parsed.text);
              }
            } catch {
              controller.enqueue(content);
            }
          }
        }
      },
    });
  },
};
