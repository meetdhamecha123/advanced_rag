// ── Health & Cache Types ─────────────────────────────────────────────────────

export interface HealthResponse {
  status: 'healthy' | 'degraded' | 'unhealthy';
  version: string;
  environment: string;
  components: Record<string, string>;
}

export interface CacheStats {
  entries: number;
  size_mb: number;
  enabled: boolean;
}
