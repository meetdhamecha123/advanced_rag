import { useState } from 'react';
import {
  Box,
  Grid,
  Card,
  CardContent,
  Typography,
  Chip,
  alpha,
  Divider,
  IconButton,
  Tooltip,
  Button,
  LinearProgress,
  Skeleton,
} from '@mui/material';
import {
  Description,
  AccountTree,
  Bolt,
  FiberManualRecord,
  Refresh,
  ArrowForward,
  CloudUpload,
  WarningAmber,
  ChatBubbleOutlineRounded,
  SpeedRounded,
  CachedRounded,
  QueryStatsRounded,
  MenuBookRounded,
} from '@mui/icons-material';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTheme } from '@mui/material/styles';
import { healthApi } from '@/api/health';
import { documentsApi } from '@/api/documents';
import { useAnalyticsOverview, useQueryStats } from '@/hooks/useAnalytics';
import { formatDate, formatFileSize, formatDuration } from '@/utils/formatters';

// ─── Metric Card ────────────────────────────────────────────────────────────
interface MetricCardProps {
  label: string;
  value: string | number;
  icon: React.ReactNode;
  accent: string;
  loading?: boolean;
}

function MetricCard({ label, value, icon, accent, loading }: MetricCardProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  return (
    <Card
      sx={{
        border: `1px solid ${theme.palette.divider}`,
        bgcolor: isDark ? alpha(theme.palette.background.paper, 0.6) : '#fff',
        boxShadow: isDark
          ? 'none'
          : '0 1px 3px rgba(0,0,0,0.06), 0 1px 2px rgba(0,0,0,0.04)',
        borderRadius: '8px',
        transition: 'box-shadow 0.2s',
        '&:hover': {
          boxShadow: isDark
            ? `0 0 0 1px ${alpha(accent, 0.3)}`
            : '0 4px 12px rgba(0,0,0,0.08)',
        },
      }}
    >
      <CardContent sx={{ p: 2, '&:last-child': { pb: 2 } }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <Box>
            <Typography
              variant="caption"
              sx={{
                color: theme.palette.text.secondary,
                fontWeight: 600,
                fontSize: '0.7rem',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
              }}
            >
              {label}
            </Typography>
            {loading ? (
              <Skeleton width={60} height={40} sx={{ mt: 0.5 }} />
            ) : (
              <Typography
                sx={{
                  fontSize: '1.25rem',
                  fontWeight: 700,
                  lineHeight: 1.1,
                  mt: 0.5,
                  color: theme.palette.text.primary,
                  letterSpacing: '-0.02em',
                }}
              >
                {value}
              </Typography>
            )}
          </Box>
          <Box
            sx={{
              width: 36,
              height: 36,
              borderRadius: '6px',
              bgcolor: alpha(accent, 0.1),
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: accent,
              flexShrink: 0,
            }}
          >
            {icon}
          </Box>
        </Box>
      </CardContent>
    </Card>
  );
}

// ─── Section Header ──────────────────────────────────────────────────────────
function SectionHeader({
  title,
  action,
}: {
  title: string;
  action?: React.ReactNode;
}) {
  const theme = useTheme();
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        mb: 1.5,
      }}
    >
      <Typography
        variant="caption"
        sx={{
          fontWeight: 700,
          fontSize: '0.7rem',
          textTransform: 'uppercase',
          letterSpacing: '0.1em',
          color: theme.palette.text.secondary,
        }}
      >
        {title}
      </Typography>
      {action}
    </Box>
  );
}

// ─── Status Dot ──────────────────────────────────────────────────────────────
function StatusDot({ status }: { status: string }) {
  const theme = useTheme();
  const isOk = status === 'ok' || status === 'configured' || status === 'healthy';
  const color = isOk ? theme.palette.success.main : theme.palette.error.main;

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
      <Box
        sx={{
          width: 7,
          height: 7,
          borderRadius: '50%',
          bgcolor: color,
          boxShadow: isOk ? `0 0 0 3px ${alpha(color, 0.2)}` : 'none',
          animation: isOk ? 'pulse 2.5s ease-in-out infinite' : 'none',
          '@keyframes pulse': {
            '0%, 100%': { boxShadow: `0 0 0 3px ${alpha(color, 0.25)}` },
            '50%': { boxShadow: `0 0 0 5px ${alpha(color, 0.05)}` },
          },
        }}
      />
      <Typography
        variant="body2"
        sx={{
          fontSize: '0.75rem',
          fontWeight: 600,
          color,
        }}
      >
        {status}
      </Typography>
    </Box>
  );
}

// ─── Dashboard ───────────────────────────────────────────────────────────────
export default function Dashboard() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const navigate = useNavigate();
  const [healthKey, setHealthKey] = useState(0);

  const { data: health, isLoading: healthLoading } = useQuery({
    queryKey: ['health', 'ready', healthKey],
    queryFn: healthApi.readiness,
    refetchInterval: 60_000,
  });

  const { data: docs, isLoading: docsLoading } = useQuery({
    queryKey: ['documents', 'dashboard'],
    queryFn: () => documentsApi.list(1, 8),
  });

  const { data: overview, isLoading: overviewLoading } = useAnalyticsOverview();
  const { data: qStats, isLoading: qStatsLoading } = useQueryStats();

  const totalDocs = overview?.total_documents ?? docs?.total ?? 0;
  const totalChunks = overview?.total_chunks ?? docs?.documents.reduce((s, d) => s + (d.chunk_count ?? 0), 0) ?? 0;
  const totalPages = overview?.total_pages ?? 0;
  const totalSessions = overview?.total_chat_sessions ?? 0;
  const failedDocs = docs?.documents.filter((d) => d.status === 'failed') ?? [];
  const anyLoading = docsLoading || overviewLoading;
  const isHealthy = health?.status === 'healthy';

  const cardBg = isDark ? alpha(theme.palette.background.paper, 0.6) : '#fff';
  const cardShadow = isDark
    ? 'none'
    : '0 1px 3px rgba(0,0,0,0.06), 0 1px 2px rgba(0,0,0,0.04)';

  return (
    <Box sx={{ maxWidth: 1100 }}>
      {/* ── Page title ── */}
      <Box sx={{ mb: 2.5 }}>
        <Typography variant="h6" sx={{ fontWeight: 700, fontSize: '1.05rem', color: theme.palette.text.primary, letterSpacing: '-0.01em' }}>
          Dashboard
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.2, fontSize: '0.78rem' }}>
          Overview of your RAG knowledge base
        </Typography>
      </Box>

      {/* ── Failure banner (if any failed docs) ── */}
      {failedDocs.length > 0 && (
        <Box
          sx={{
            mb: 2.5,
            px: 2,
            py: 1.5,
            borderRadius: '8px',
            bgcolor: alpha(theme.palette.error.main, isDark ? 0.12 : 0.06),
            border: `1px solid ${alpha(theme.palette.error.main, 0.2)}`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 2,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
            <WarningAmber sx={{ fontSize: 18, color: theme.palette.error.main }} />
            <Typography variant="body2" sx={{ fontWeight: 600, color: theme.palette.error.main }}>
              {failedDocs.length} document{failedDocs.length > 1 ? 's' : ''} failed to process
            </Typography>
          </Box>
          <Button
            size="small"
            variant="outlined"
            color="error"
            onClick={() => navigate('/documents?status=failed')}
            sx={{ fontSize: '0.72rem', height: 28, borderRadius: 1.5 }}
          >
            View & Retry
          </Button>
        </Box>
      )}

      {/* ── Row 1: Key Metrics ── */}
      <SectionHeader title="Key Metrics" />
      <Grid container spacing={1.5} sx={{ mb: 3 }}>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Documents"
            value={totalDocs}
            icon={<Description sx={{ fontSize: 18 }} />}
            accent={theme.palette.primary.main}
            loading={anyLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Chunks"
            value={totalChunks > 999 ? `${(totalChunks / 1000).toFixed(1)}k` : totalChunks}
            icon={<AccountTree sx={{ fontSize: 18 }} />}
            accent={theme.palette.secondary.main}
            loading={anyLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Pages"
            value={totalPages}
            icon={<MenuBookRounded sx={{ fontSize: 18 }} />}
            accent={theme.palette.info.main}
            loading={anyLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Status"
            value={isHealthy ? 'Healthy' : 'Degraded'}
            icon={
              <FiberManualRecord
                sx={{
                  fontSize: 18,
                  color: isHealthy ? theme.palette.success.main : theme.palette.error.main,
                }}
              />
            }
            accent={isHealthy ? theme.palette.success.main : theme.palette.error.main}
            loading={healthLoading}
          />
        </Grid>
      </Grid>

      {/* ── Row 2: Query Performance ── */}
      <SectionHeader title="Query Performance" />
      <Grid container spacing={1.5} sx={{ mb: 3 }}>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Total Queries"
            value={qStats?.total_queries ?? 0}
            icon={<QueryStatsRounded sx={{ fontSize: 18 }} />}
            accent={theme.palette.primary.main}
            loading={qStatsLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Avg Retrieval"
            value={qStats?.avg_retrieval_ms != null ? formatDuration(qStats.avg_retrieval_ms) : '—'}
            icon={<SpeedRounded sx={{ fontSize: 18 }} />}
            accent={theme.palette.secondary.main}
            loading={qStatsLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Cache Hit Rate"
            value={qStats ? `${Math.round(qStats.cache_hit_rate * 100)}%` : '—'}
            icon={<CachedRounded sx={{ fontSize: 18 }} />}
            accent={theme.palette.warning.main}
            loading={qStatsLoading}
          />
        </Grid>
        <Grid size={{ xs: 6, md: 3 }}>
          <MetricCard
            label="Chat Sessions"
            value={totalSessions}
            icon={<ChatBubbleOutlineRounded sx={{ fontSize: 18 }} />}
            accent={'#8B5CF6'}
            loading={anyLoading}
          />
        </Grid>
      </Grid>

      {/* ── Row 2: System Health + Recent Docs ── */}
      <Grid container spacing={2}>
        {/* System Health */}
        <Grid size={{ xs: 12, md: 5 }}>
          <SectionHeader
            title="System Health"
            action={
              <Tooltip title="Refresh">
                <IconButton
                  size="small"
                  onClick={() => setHealthKey((k) => k + 1)}
                  sx={{ color: theme.palette.text.secondary, width: 28, height: 28 }}
                >
                  <Refresh sx={{ fontSize: 15 }} />
                </IconButton>
              </Tooltip>
            }
          />
          <Card
            sx={{
              border: `1px solid ${theme.palette.divider}`,
              bgcolor: cardBg,
              boxShadow: cardShadow,
              borderRadius: '8px',
            }}
          >
            <CardContent sx={{ p: 0, '&:last-child': { pb: 0 } }}>
              {healthLoading ? (
                <Box sx={{ p: 2.5 }}>
                  {[1, 2, 3, 4].map((n) => (
                    <Skeleton key={n} height={36} sx={{ mb: 0.5 }} />
                  ))}
                </Box>
              ) : health?.components ? (
                Object.entries(health.components).map(([name, status], i, arr) => (
                  <Box key={name}>
                    <Box
                      sx={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        px: 2.5,
                        py: 1.5,
                      }}
                    >
                      <Typography
                        variant="body2"
                        sx={{
                          fontWeight: 500,
                          textTransform: 'capitalize',
                          color: theme.palette.text.primary,
                          fontSize: '0.83rem',
                        }}
                      >
                        {name}
                      </Typography>
                      <StatusDot status={status} />
                    </Box>
                    {i < arr.length - 1 && <Divider />}
                  </Box>
                ))
              ) : (
                <Box sx={{ px: 2.5, py: 3, textAlign: 'center' }}>
                  <Typography variant="body2" color="text.secondary">
                    Unable to fetch health status
                  </Typography>
                </Box>
              )}

              {/* Overall status footer */}
              {health && (
                <>
                  <Divider />
                  <Box
                    sx={{
                      px: 2.5,
                      py: 1.25,
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      bgcolor: isHealthy
                        ? alpha(theme.palette.success.main, isDark ? 0.08 : 0.04)
                        : alpha(theme.palette.error.main, isDark ? 0.08 : 0.04),
                      borderRadius: '0 0 8px 8px',
                    }}
                  >
                    <Typography
                      variant="caption"
                      sx={{
                        fontWeight: 700,
                        color: isHealthy ? theme.palette.success.main : theme.palette.error.main,
                        fontSize: '0.7rem',
                        textTransform: 'uppercase',
                        letterSpacing: '0.06em',
                      }}
                    >
                      {isHealthy ? 'All systems operational' : 'Degraded performance'}
                    </Typography>
                    {health.version && (
                      <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.68rem' }}>
                        v{health.version}
                      </Typography>
                    )}
                  </Box>
                </>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* Recent Documents */}
        <Grid size={{ xs: 12, md: 7 }}>
          <SectionHeader
            title="Recent Documents"
            action={
              <Button
                size="small"
                endIcon={<ArrowForward sx={{ fontSize: 13 }} />}
                onClick={() => navigate('/documents')}
                sx={{
                  fontSize: '0.72rem',
                  color: theme.palette.primary.main,
                  fontWeight: 600,
                  px: 1,
                  height: 24,
                  '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.06) },
                }}
              >
                View all
              </Button>
            }
          />
          <Card
            sx={{
              border: `1px solid ${theme.palette.divider}`,
              bgcolor: cardBg,
              boxShadow: cardShadow,
              borderRadius: '8px',
            }}
          >
            <CardContent sx={{ p: 0, '&:last-child': { pb: 0 } }}>
              {docsLoading ? (
                <Box sx={{ p: 2.5 }}>
                  {[1, 2, 3, 4].map((n) => (
                    <Skeleton key={n} height={48} sx={{ mb: 0.5, borderRadius: 1 }} />
                  ))}
                </Box>
              ) : docs?.documents.length === 0 ? (
                <Box
                  sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    py: 3,
                    gap: 1.5,
                  }}
                >
                  <Box
                    sx={{
                      width: 48,
                      height: 48,
                      borderRadius: '50%',
                      bgcolor: alpha(theme.palette.primary.main, 0.08),
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <CloudUpload sx={{ color: theme.palette.primary.main, fontSize: 22 }} />
                  </Box>
                  <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 500 }}>
                    No documents yet
                  </Typography>
                  <Button
                    size="small"
                    variant="contained"
                    onClick={() => navigate('/documents')}
                    sx={{ borderRadius: '6px', fontSize: '0.78rem' }}
                  >
                    Upload your first document
                  </Button>
                </Box>
              ) : (
                docs?.documents.map((doc, i, arr) => {
                  const isFailed = doc.status === 'failed';
                  const isProcessing = doc.status === 'processing';

                  return (
                    <Box key={doc.id}>
                      <Box
                        onClick={() => navigate(`/documents/${doc.id}`)}
                        sx={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 2,
                          px: 2.5,
                          py: 1.5,
                          cursor: 'pointer',
                          transition: 'background-color 0.15s',
                          bgcolor: isFailed
                            ? alpha(theme.palette.error.main, isDark ? 0.07 : 0.03)
                            : 'transparent',
                          '&:hover': {
                            bgcolor: isFailed
                              ? alpha(theme.palette.error.main, isDark ? 0.1 : 0.05)
                              : alpha(theme.palette.primary.main, isDark ? 0.06 : 0.03),
                          },
                        }}
                      >
                        {/* File icon */}
                        <Box
                          sx={{
                            width: 32,
                            height: 32,
                            borderRadius: '8px',
                            bgcolor: isFailed
                              ? alpha(theme.palette.error.main, 0.1)
                              : alpha(theme.palette.primary.main, 0.08),
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            flexShrink: 0,
                          }}
                        >
                          <Description
                            sx={{
                              fontSize: 16,
                              color: isFailed
                                ? theme.palette.error.main
                                : theme.palette.primary.main,
                            }}
                          />
                        </Box>

                        {/* Doc info */}
                        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
                          <Typography
                            variant="body2"
                            sx={{
                              fontWeight: 600,
                              fontSize: '0.83rem',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              color: isFailed ? theme.palette.error.main : theme.palette.text.primary,
                            }}
                          >
                            {doc.name}
                          </Typography>
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 0.2 }}>
                            <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.68rem' }}>
                              {formatFileSize(doc.file_size)}
                            </Typography>
                            <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.68rem' }}>·</Typography>
                            <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.68rem' }}>
                              {formatDate(doc.created_at)}
                            </Typography>
                          </Box>
                          {isProcessing && doc.total_chunks && doc.chunks_completed != null && (
                            <LinearProgress
                              variant="determinate"
                              value={(doc.chunks_completed / doc.total_chunks) * 100}
                              sx={{ mt: 0.75, height: 2, borderRadius: 1 }}
                            />
                          )}
                        </Box>

                        {/* Status badge */}
                        <Chip
                          label={doc.status}
                          size="small"
                          sx={{
                            height: 20,
                            fontSize: '0.65rem',
                            fontWeight: 700,
                            flexShrink: 0,
                            bgcolor:
                              doc.status === 'indexed'
                                ? alpha(theme.palette.success.main, isDark ? 0.15 : 0.1)
                                : doc.status === 'processing'
                                  ? alpha(theme.palette.info.main, isDark ? 0.15 : 0.1)
                                  : doc.status === 'failed'
                                    ? alpha(theme.palette.error.main, isDark ? 0.2 : 0.1)
                                    : alpha(theme.palette.warning.main, isDark ? 0.15 : 0.1),
                            color:
                              doc.status === 'indexed'
                                ? theme.palette.success.main
                                : doc.status === 'processing'
                                  ? theme.palette.info.main
                                  : doc.status === 'failed'
                                    ? theme.palette.error.main
                                    : theme.palette.warning.main,
                            border: 'none',
                            '& .MuiChip-label': { px: 1 },
                          }}
                        />
                      </Box>
                      {i < arr.length - 1 && <Divider />}
                    </Box>
                  );
                })
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </Box>
  );
}
