/**
 * useStreamingChat — SSE streaming hook for the query/stream endpoint.
 *
 * Returns:
 *   streamingText  — live accumulated text while streaming
 *   isStreaming    — true while tokens are arriving
 *   startStream    — call with QueryRequest to begin streaming
 *   stopStream     — call to abort the in-flight stream
 */

import { useState, useRef, useCallback } from 'react';
import { API_BASE } from '@/api/client';
import type { QueryRequest, RAGResponse } from '@/types/query';

interface UseStreamingChatReturn {
  streamingText: string;
  isStreaming: boolean;
  streamError: string | null;
  startStream: (req: QueryRequest) => Promise<RAGResponse | null>;
  stopStream: () => void;
}

export function useStreamingChat(): UseStreamingChatReturn {
  const [streamingText, setStreamingText] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const stopStream = useCallback(() => {
    abortRef.current?.abort();
    setIsStreaming(false);
  }, []);

  const startStream = useCallback(
    async (req: QueryRequest): Promise<RAGResponse | null> => {
      // Abort any in-flight stream
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setStreamingText('');
      setStreamError(null);
      setIsStreaming(true);

      try {
        const res = await fetch(`${API_BASE}/query/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...req, stream: true }),
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`Stream failed: ${res.status} ${res.statusText}`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let accumulated = '';
        let finalResponse: RAGResponse | null = null;

        // eslint-disable-next-line no-constant-condition
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          const text = decoder.decode(value, { stream: true });
          const lines = text.split('\n');

          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const payload = line.slice(6).trim();

            if (payload === '[DONE]') break;

            // Try to parse as JSON (final metadata event from backend)
            if (payload.startsWith('{')) {
              try {
                finalResponse = JSON.parse(payload) as RAGResponse;
              } catch {
                // Not JSON — treat as plain text token
                accumulated += payload;
                setStreamingText(accumulated);
              }
            } else {
              accumulated += payload;
              setStreamingText(accumulated);
            }
          }
        }

        return finalResponse;
      } catch (err: unknown) {
        if (err instanceof Error && err.name === 'AbortError') return null;
        const message = err instanceof Error ? err.message : 'Stream failed';
        setStreamError(message);
        return null;
      } finally {
        setIsStreaming(false);
      }
    },
    [],
  );

  return { streamingText, isStreaming, streamError, startStream, stopStream };
}
