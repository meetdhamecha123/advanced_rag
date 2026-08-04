/**
 * useStreamingChat — SSE streaming hook for the query/stream endpoint.
 *
 * Handles two SSE event types emitted by the backend:
 *   - `data: <text>`          → answer token (appended to streamingText)
 *   - `event: citations`      → JSON payload with citations + confidence
 *   - `data: [DONE]`          → stream complete
 *
 * Returns:
 *   streamingText  — live accumulated text while streaming
 *   streamCitations — citations received via `event: citations` SSE event
 *   streamMeta     — confidence score + timing received post-stream
 *   isStreaming    — true while tokens are arriving
 *   startStream    — call with QueryRequest to begin streaming
 *   stopStream     — call to abort the in-flight stream
 */

import { useState, useRef, useCallback } from 'react';
import { API_BASE } from '@/api/client';
import type { QueryRequest, RAGResponse, Citation, CitationsSSEEvent, ConfidenceLevel, HallucinationRisk } from '@/types/query';

export interface StreamMeta {
  retrieval_time_ms: number | null;
  generation_time_ms: number | null;
  total_time_ms: number | null;
  confidence_score: number | null;
  confidence_level: ConfidenceLevel | null;
  hallucination_risk: HallucinationRisk | null;
  confidence_reason: string | null;
  from_cache: boolean;
}

interface UseStreamingChatReturn {
  streamingText: string;
  streamCitations: Citation[];
  streamMeta: StreamMeta | null;
  isStreaming: boolean;
  streamError: string | null;
  startStream: (req: QueryRequest) => Promise<RAGResponse | null>;
  stopStream: () => void;
  resetStream: () => void;
}

export function useStreamingChat(): UseStreamingChatReturn {
  const [streamingText, setStreamingText] = useState('');
  const [streamCitations, setStreamCitations] = useState<Citation[]>([]);
  const [streamMeta, setStreamMeta] = useState<StreamMeta | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const resetStream = useCallback(() => {
    setStreamingText('');
    setStreamCitations([]);
    setStreamMeta(null);
    setStreamError(null);
  }, []);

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

      resetStream();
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

        // SSE parsing state
        let currentEventType = 'message'; // default SSE event type
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          
          buffer += decoder.decode(value, { stream: true });

          // Split on double newline (SSE event boundaries)
          const events = buffer.split('\n\n');
          buffer = events.pop() ?? ''; // keep incomplete event in buffer

          for (const eventBlock of events) {
            const lines = eventBlock.split('\n');
            currentEventType = 'message'; // reset per event

            let dataPayload = '';

            for (const line of lines) {
              if (line.startsWith('event: ')) {
                currentEventType = line.slice(7).trim();
              } else if (line.startsWith('data: ')) {
                dataPayload = line.slice(6).trim();
              }
            }

            if (!dataPayload) continue;

            // ── Handle `event: citations` ──────────────────────────────
            if (currentEventType === 'citations') {
              try {
                const payload = JSON.parse(dataPayload) as CitationsSSEEvent;
                setStreamCitations(payload.citations ?? []);
                setStreamMeta({
                  retrieval_time_ms: payload.retrieval_time_ms ?? null,
                  generation_time_ms: payload.generation_time_ms ?? null,
                  total_time_ms: payload.total_time_ms ?? null,
                  confidence_score: payload.confidence_score ?? null,
                  confidence_level: payload.confidence_level ?? null,
                  hallucination_risk: payload.hallucination_risk ?? null,
                  confidence_reason: payload.confidence_reason ?? null,
                  from_cache: false,
                });
              } catch {
                // Malformed citations payload — ignore
              }
              continue;
            }

            // ── Handle default `data:` answer tokens ───────────────────
            if (dataPayload === '[DONE]') break;

            if (currentEventType === 'done') {
              try {
                const payload = JSON.parse(dataPayload);
                setStreamCitations(payload.citations ?? []);
                setStreamMeta({
                  retrieval_time_ms: payload.retrieval_time_ms ?? null,
                  generation_time_ms: payload.generation_time_ms ?? null,
                  total_time_ms: payload.total_time_ms ?? null,
                  confidence_score: payload.confidence_score ?? null,
                  confidence_level: payload.confidence_level ?? null,
                  hallucination_risk: payload.hallucination_risk ?? null,
                  confidence_reason: payload.confidence_reason ?? null,
                  from_cache: false,
                });
              } catch {
                // Ignore malformed done payloads
              }
              continue;
            }

            // Try to parse as JSON (text chunks or final metadata)
            if (dataPayload.startsWith('{')) {
              try {
                const parsed = JSON.parse(dataPayload) as Partial<RAGResponse> & { text?: string };
                if (parsed.text) {
                  accumulated += parsed.text;
                  setStreamingText(accumulated);
                  continue;
                }
                finalResponse = parsed as RAGResponse;
                // Also populate citations from final response if not already set
                if (finalResponse.citations?.length) {
                  setStreamCitations(finalResponse.citations);
                }
                if (finalResponse.confidence_score !== null) {
                  setStreamMeta({
                    retrieval_time_ms: finalResponse.retrieval_time_ms,
                    generation_time_ms: finalResponse.generation_time_ms,
                    total_time_ms: finalResponse.total_time_ms,
                    confidence_score: finalResponse.confidence_score,
                    confidence_level: finalResponse.confidence_level,
                    hallucination_risk: finalResponse.hallucination_risk,
                    confidence_reason: finalResponse.confidence_reason,
                    from_cache: finalResponse.from_cache,
                  });
                }
              } catch {
                accumulated += dataPayload;
                setStreamingText(accumulated);
              }
            } else {
              accumulated += dataPayload;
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
    [resetStream],
  );

  return { streamingText, streamCitations, streamMeta, isStreaming, streamError, startStream, stopStream, resetStream };
}
