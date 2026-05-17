import client from './client';

export interface ProviderMetrics {
  provider: string;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  rate_limit_hits: number;
  success_rate: number;
  error_rate: number;
  circuit_breaker_trips: number;
  total_tokens_used: number;
  latency: {
    count: number;
    avg_ms: number;
    p50_ms: number;
    p95_ms: number;
    p99_ms: number;
  };
  uptime_seconds: number;
}

export interface MetricsResponse {
  uptime_seconds: number;
  total_requests: number;
  total_successful: number;
  total_failed: number;
  total_rate_limits: number;
  global_success_rate: number;
  providers: Record<string, ProviderMetrics>;
}

export interface KeyStatus {
  index: number;
  available: boolean;
  cooldown_remaining_s: number;
  total_requests: number;
  total_errors: number;
}

export interface CircuitBreakerStatus {
  state: 'closed' | 'open' | 'half_open';
  consecutive_failures: number;
  total_trips: number;
  seconds_in_state: number;
  recovery_timeout_s: number;
}

export interface ProviderHealth {
  model: string;
  total_keys: number;
  available_keys: number;
  keys: KeyStatus[];
  circuit_breaker: CircuitBreakerStatus;
}

export interface LLMHealthResponse {
  status: 'healthy' | 'degraded' | 'unhealthy' | 'unknown';
  total_keys: number;
  available_keys: number;
  providers: Record<string, ProviderHealth>;
}

export interface ProviderInfo {
  name: string;
  model: string;
  total_keys: number;
  available_keys: number;
  circuit_state: string;
  total_trips: number;
}

export interface ProvidersResponse {
  providers: ProviderInfo[];
  is_available: boolean;
  total_keys: number;
}

export const monitoringApi = {
  getMetrics: async (): Promise<MetricsResponse> => {
    const { data } = await client.get<MetricsResponse>('/metrics');
    return data;
  },
  getLLMHealth: async (): Promise<LLMHealthResponse> => {
    const { data } = await client.get<LLMHealthResponse>('/llm/health');
    return data;
  },
  getProviders: async (): Promise<ProvidersResponse> => {
    const { data } = await client.get<ProvidersResponse>('/llm/providers');
    return data;
  },
};
