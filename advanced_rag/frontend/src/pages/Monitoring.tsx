/**
 * Monitoring Page — live dashboard showing LLM provider health,
 * performance metrics, circuit breaker status, and key pool state.
 *
 * Auto-refreshes every 5 seconds for near-real-time data.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Box, Typography, Chip, alpha, LinearProgress, Tooltip,
  IconButton,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  MonitorHeartRounded,
  SpeedRounded,
  KeyRounded,
  RefreshRounded,
  CheckCircleOutlined,
  ErrorOutlined,
  WarningAmber,
  ElectricBoltRounded,
  TimerRounded,
  TrendingUpRounded,
  ShieldRounded,
  CloudQueueRounded,
} from '@mui/icons-material';
import {
  monitoringApi,
  type MetricsResponse,
  type LLMHealthResponse,
  type ProviderHealth,
  type ProviderMetrics,
} from '@/api/monitoring';

/* ─── Refresh interval ───────────────────────────────────────────────── */
const REFRESH_MS = 5_000;

/* ─── Provider branding ──────────────────────────────────────────────── */
const PROVIDER_COLORS: Record<string, string> = {
  gemini: '#4285F4',
  groq: '#F97316',
  openrouter: '#8B5CF6',
};

const PROVIDER_LABELS: Record<string, string> = {
  gemini: 'Google Gemini',
  groq: 'Groq',
  openrouter: 'OpenRouter',
};

/* ─── Circuit breaker colors ─────────────────────────────────────────── */
const CB_COLORS: Record<string, string> = {
  closed: '#22C55E',
  open: '#EF4444',
  half_open: '#F59E0B',
};

export default function Monitoring() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { data: metrics, isLoading: metricsLoading, refetch: refetchMetrics } = useQuery({
    queryKey: ['monitoring', 'metrics'],
    queryFn: monitoringApi.getMetrics,
    refetchInterval: REFRESH_MS,
  });

  const { data: health, isLoading: healthLoading, refetch: refetchHealth } = useQuery({
    queryKey: ['monitoring', 'health'],
    queryFn: monitoringApi.getLLMHealth,
    refetchInterval: REFRESH_MS,
  });

  const isLoading = metricsLoading || healthLoading;

  const bg = isDark ? '#0B0F19' : '#F5F7FA';
  const cardBg = isDark ? 'rgba(255,255,255,0.03)' : '#fff';
  const border = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)';

  const handleRefresh = () => {
    refetchMetrics();
    refetchHealth();
  };

  return (
    <Box sx={{ height: '100%', overflow: 'auto', bgcolor: bg, p: 3 }}>
      {/* ── Header ────────────────────────────────────────────────────── */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 3 }}>
        <MonitorHeartRounded sx={{ fontSize: 28, color: theme.palette.primary.main }} />
        <Box sx={{ flex: 1 }}>
          <Typography sx={{ fontSize: '1.3rem', fontWeight: 800, letterSpacing: '-0.02em' }}>
            System Monitor
          </Typography>
          <Typography sx={{ fontSize: '0.72rem', color: 'text.disabled' }}>
            LLM Provider Health · Performance Metrics · Circuit Breakers
          </Typography>
        </Box>
        <Tooltip title="Refresh now">
          <IconButton onClick={handleRefresh} size="small" sx={{ color: 'text.disabled' }}>
            <RefreshRounded sx={{ fontSize: 18 }} />
          </IconButton>
        </Tooltip>
        {health && (
          <Chip
            icon={health.status === 'healthy' ? <CheckCircleOutlined /> : <WarningAmber />}
            label={health.status?.toUpperCase()}
            size="small"
            sx={{
              fontWeight: 700,
              fontSize: '0.65rem',
              bgcolor: alpha(
                health.status === 'healthy' ? '#22C55E'
                  : health.status === 'degraded' ? '#F59E0B' : '#EF4444',
                isDark ? 0.15 : 0.1
              ),
              color: health.status === 'healthy' ? '#22C55E'
                : health.status === 'degraded' ? '#F59E0B' : '#EF4444',
            }}
          />
        )}
      </Box>

      {isLoading && <LinearProgress sx={{ mb: 2, borderRadius: 1 }} />}

      {/* ── Global Stats Bar ──────────────────────────────────────────── */}
      {metrics && (
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
            gap: 1.5, mb: 3,
          }}
        >
          <StatCard
            icon={<SpeedRounded />}
            label="Total Requests"
            value={metrics.total_requests.toLocaleString()}
            color={theme.palette.primary.main}
          />
          <StatCard
            icon={<CheckCircleOutlined />}
            label="Success Rate"
            value={`${metrics.global_success_rate}%`}
            color="#22C55E"
          />
          <StatCard
            icon={<ErrorOutlined />}
            label="Failed"
            value={metrics.total_failed.toLocaleString()}
            color={metrics.total_failed > 0 ? '#EF4444' : '#22C55E'}
          />
          <StatCard
            icon={<ElectricBoltRounded />}
            label="Rate Limits"
            value={metrics.total_rate_limits.toLocaleString()}
            color={metrics.total_rate_limits > 0 ? '#F59E0B' : '#22C55E'}
          />
          <StatCard
            icon={<TimerRounded />}
            label="Uptime"
            value={formatUptime(metrics.uptime_seconds)}
            color={theme.palette.info.main}
          />
        </Box>
      )}

      {/* ── Provider Cards ────────────────────────────────────────────── */}
      {health && (
        <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 2, mb: 3 }}>
          {Object.entries(health.providers || {}).map(([name, provider]) => (
            <ProviderCard
              key={name}
              name={name}
              health={provider}
              metrics={metrics?.providers?.[name]}
            />
          ))}
        </Box>
      )}

      {/* ── Key Pool Overview ─────────────────────────────────────────── */}
      {health && (
        <Box
          sx={{
            p: 2,
            borderRadius: '12px',
            bgcolor: cardBg,
            border: `1px solid ${border}`,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
            <KeyRounded sx={{ fontSize: 18, color: theme.palette.primary.main }} />
            <Typography sx={{ fontSize: '0.85rem', fontWeight: 700 }}>
              Key Pool Overview
            </Typography>
            <Chip
              label={`${health.available_keys}/${health.total_keys} available`}
              size="small"
              sx={{
                ml: 'auto',
                fontWeight: 700,
                fontSize: '0.6rem',
                bgcolor: alpha(theme.palette.primary.main, isDark ? 0.12 : 0.08),
                color: theme.palette.primary.main,
              }}
            />
          </Box>

          {Object.entries(health.providers || {}).map(([name, provider]) => (
            <KeyPoolRow key={name} name={name} provider={provider} />
          ))}
        </Box>
      )}
    </Box>
  );
}

/* ═══ Sub-Components ═══════════════════════════════════════════════════════ */

function StatCard({
  icon, label, value, color,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  color: string;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      sx={{
        p: 1.5,
        borderRadius: '10px',
        bgcolor: isDark ? 'rgba(255,255,255,0.03)' : '#fff',
        border: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
        display: 'flex',
        alignItems: 'center',
        gap: 1.25,
      }}
    >
      <Box
        sx={{
          width: 36, height: 36, borderRadius: '8px',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          bgcolor: alpha(color, isDark ? 0.12 : 0.08),
          color: color,
          '& svg': { fontSize: 18 },
        }}
      >
        {icon}
      </Box>
      <Box>
        <Typography sx={{ fontSize: '1.1rem', fontWeight: 800, color, lineHeight: 1.2 }}>
          {value}
        </Typography>
        <Typography sx={{ fontSize: '0.6rem', color: 'text.disabled', fontWeight: 600 }}>
          {label}
        </Typography>
      </Box>
    </Box>
  );
}

function ProviderCard({
  name, health, metrics,
}: {
  name: string;
  health: ProviderHealth;
  metrics?: ProviderMetrics;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const color = PROVIDER_COLORS[name] || theme.palette.primary.main;
  const label = PROVIDER_LABELS[name] || name;
  const cb = health.circuit_breaker;
  const cbColor = CB_COLORS[cb?.state || 'closed'] || '#22C55E';

  return (
    <Box
      sx={{
        p: 2, borderRadius: '12px',
        bgcolor: isDark ? 'rgba(255,255,255,0.03)' : '#fff',
        border: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
        transition: 'all 0.2s',
        '&:hover': {
          borderColor: alpha(color, 0.3),
          boxShadow: `0 4px 24px ${alpha(color, 0.08)}`,
        },
      }}
    >
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5 }}>
        <CloudQueueRounded sx={{ fontSize: 20, color }} />
        <Box sx={{ flex: 1 }}>
          <Typography sx={{ fontSize: '0.85rem', fontWeight: 700 }}>{label}</Typography>
          <Typography sx={{ fontSize: '0.6rem', color: 'text.disabled', fontFamily: 'monospace' }}>
            {health.model}
          </Typography>
        </Box>

        {/* Circuit breaker badge */}
        <Tooltip title={`Circuit: ${cb?.state || 'unknown'} (${cb?.total_trips || 0} trips)`}>
          <Chip
            icon={<ShieldRounded sx={{ fontSize: '12px !important' }} />}
            label={cb?.state?.toUpperCase() || 'UNKNOWN'}
            size="small"
            sx={{
              fontWeight: 700,
              fontSize: '0.55rem',
              bgcolor: alpha(cbColor, isDark ? 0.15 : 0.1),
              color: cbColor,
              '& .MuiChip-icon': { color: cbColor },
            }}
          />
        </Tooltip>
      </Box>

      {/* Key availability bar */}
      <Box sx={{ mb: 1.5 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
          <Typography sx={{ fontSize: '0.6rem', color: 'text.disabled', fontWeight: 600 }}>
            Keys Available
          </Typography>
          <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color }}>
            {health.available_keys}/{health.total_keys}
          </Typography>
        </Box>
        <LinearProgress
          variant="determinate"
          value={health.total_keys ? (health.available_keys / health.total_keys) * 100 : 0}
          sx={{
            height: 6, borderRadius: 3,
            bgcolor: alpha(color, 0.1),
            '& .MuiLinearProgress-bar': {
              bgcolor: color,
              borderRadius: 3,
            },
          }}
        />
      </Box>

      {/* Metrics grid */}
      {metrics && (
        <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 1 }}>
          <MiniStat label="Requests" value={metrics.total_requests} />
          <MiniStat label="Success" value={`${metrics.success_rate}%`} />
          <MiniStat label="Avg Latency" value={`${metrics.latency?.avg_ms || 0}ms`} />
          <MiniStat label="P95" value={`${metrics.latency?.p95_ms || 0}ms`} />
          <MiniStat label="Rate Limits" value={metrics.rate_limit_hits} />
          <MiniStat label="CB Trips" value={metrics.circuit_breaker_trips} />
        </Box>
      )}
    </Box>
  );
}

function MiniStat({ label, value }: { label: string; value: string | number }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      sx={{
        p: 0.75, borderRadius: '6px',
        bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.02)',
        textAlign: 'center',
      }}
    >
      <Typography sx={{ fontSize: '0.78rem', fontWeight: 800, lineHeight: 1.2 }}>
        {value}
      </Typography>
      <Typography sx={{ fontSize: '0.5rem', color: 'text.disabled', fontWeight: 600 }}>
        {label}
      </Typography>
    </Box>
  );
}

function KeyPoolRow({ name, provider }: { name: string; provider: ProviderHealth }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const color = PROVIDER_COLORS[name] || theme.palette.primary.main;

  return (
    <Box sx={{ mb: 1.5, '&:last-child': { mb: 0 } }}>
      <Typography sx={{ fontSize: '0.65rem', fontWeight: 700, color, mb: 0.5 }}>
        {PROVIDER_LABELS[name] || name}
      </Typography>
      <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
        {provider.keys?.map((key, i) => {
          const isAvailable = key.available;
          const cooldown = key.cooldown_remaining_s;

          return (
            <Tooltip
              key={i}
              title={
                isAvailable
                  ? `Key #${i + 1}: Active (${key.total_requests} reqs, ${key.total_errors} errors)`
                  : `Key #${i + 1}: Cooldown ${cooldown.toFixed(0)}s (${key.total_errors} errors)`
              }
            >
              <Box
                sx={{
                  width: 28, height: 28,
                  borderRadius: '6px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '0.55rem',
                  fontWeight: 800,
                  fontFamily: 'monospace',
                  cursor: 'default',
                  transition: 'all 0.3s',
                  bgcolor: isAvailable
                    ? alpha(color, isDark ? 0.15 : 0.1)
                    : isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.04)',
                  color: isAvailable ? color : 'text.disabled',
                  border: `1px solid ${isAvailable ? alpha(color, 0.3) : 'transparent'}`,
                  boxShadow: isAvailable
                    ? `0 0 8px ${alpha(color, 0.15)}`
                    : 'none',
                }}
              >
                {isAvailable ? `K${i + 1}` : `${cooldown.toFixed(0)}s`}
              </Box>
            </Tooltip>
          );
        })}
      </Box>
    </Box>
  );
}

/* ─── Helpers ────────────────────────────────────────────────────────────── */

function formatUptime(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(0)}s`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(0)}m`;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${h}h ${m}m`;
}
