import { Box, Card, CardContent, Typography, Button, Grid, Chip, alpha, Divider } from '@mui/material';
import {
  DeleteSweep,
  DeleteForeverRounded,
  StorageRounded,
  InfoOutlined,
  MemoryRounded,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { useState } from 'react';
import PageHeader from '@/components/common/PageHeader';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import LoadingSkeleton from '@/components/common/LoadingSkeleton';
import { cacheApi } from '@/api/cache';
import { healthApi } from '@/api/health';
import { documentsApi } from '@/api/documents';
import { useAnalyticsOverview, useQueryStats } from '@/hooks/useAnalytics';
import { useTheme } from '@mui/material/styles';
import type { ReactNode } from 'react';

export default function Settings() {
  const [flushOpen, setFlushOpen] = useState(false);
  const [purgeOpen, setPurgeOpen] = useState(false);
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { data: cacheStats, isLoading: cacheLoading } = useQuery({
    queryKey: ['cache', 'stats'],
    queryFn: cacheApi.stats,
  });

  const { data: health, isLoading: healthLoading } = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: healthApi.readiness,
  });

  const { data: overview } = useAnalyticsOverview();
  const { data: qStats } = useQueryStats();

  const flushMutation = useMutation({
    mutationFn: cacheApi.flush,
    onSuccess: () => {
      enqueueSnackbar('Cache flushed successfully', { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['cache'] });
    },
  });

  const purgeMutation = useMutation({
    mutationFn: documentsApi.purgeAll,
    onSuccess: () => {
      enqueueSnackbar('All documents purged', { variant: 'warning' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      queryClient.invalidateQueries({ queryKey: ['analytics'] });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Purge failed: ${err.message}`, { variant: 'error' });
    },
  });

  const sectionHeaderSx = {
    fontWeight: 700,
    fontSize: '0.92rem',
    mb: 2,
    pb: 1.25,
    borderBottom: `1px solid ${theme.palette.divider}`,
    display: 'flex',
    alignItems: 'center',
    gap: 1,
  };

  const cardSx = {
    border: `1px solid ${theme.palette.divider}`,
    bgcolor: isDark ? alpha(theme.palette.background.paper, 0.6) : '#fff',
    boxShadow: isDark ? 'none' : '0 1px 3px rgba(0,0,0,0.06)',
    borderRadius: '8px',
  };

  return (
    <Box sx={{ maxWidth: 900 }}>
      <PageHeader title="Settings" subtitle="System configuration and administration" />

      <Grid container spacing={2.5}>
        {/* ── Cache Management ── */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={cardSx}>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={sectionHeaderSx}>
                <StorageRounded sx={{ fontSize: 18, color: theme.palette.warning.main }} />
                Semantic Cache
              </Typography>
              {cacheLoading ? (
                <LoadingSkeleton rows={3} height={36} />
              ) : (
                <>
                  <InfoRow label="Status">
                    <Chip
                      label={cacheStats?.enabled ? 'Active' : 'Disabled'}
                      size="small"
                      color={cacheStats?.enabled ? 'success' : 'default'}
                      sx={{ fontWeight: 700, fontSize: '0.7rem' }}
                    />
                  </InfoRow>
                  <InfoRow label="Cached Entries" value={cacheStats?.entries ?? 0} />
                  <InfoRow
                    label="Cache Size"
                    value={`${(cacheStats?.size_mb ?? 0).toFixed(2)} MB`}
                  />
                  {qStats && (
                    <>
                      <InfoRow label="Hit Rate" value={`${Math.round(qStats.cache_hit_rate * 100)}%`} />
                      <InfoRow label="Total Hits" value={qStats.cache_hit_count} />
                    </>
                  )}
                  <Box sx={{ mt: 3 }}>
                    <Button
                      variant="outlined"
                      color="warning"
                      startIcon={<DeleteSweep />}
                      onClick={() => setFlushOpen(true)}
                      size="small"
                      sx={{
                        borderRadius: '6px',
                        fontSize: '0.75rem',
                        borderColor: alpha(theme.palette.warning.main, 0.5),
                        '&:hover': {
                          bgcolor: alpha(theme.palette.warning.main, 0.08),
                          borderColor: theme.palette.warning.main,
                        },
                      }}
                    >
                      Flush Cache
                    </Button>
                  </Box>
                </>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* ── System Info ── */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={cardSx}>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={sectionHeaderSx}>
                <InfoOutlined sx={{ fontSize: 18, color: theme.palette.info.main }} />
                System Information
              </Typography>
              {healthLoading ? (
                <LoadingSkeleton rows={4} height={36} />
              ) : (
                <>
                  <InfoRow label="Version" value={health?.version ?? '—'} />
                  <InfoRow label="Environment">
                    <Chip
                      label={health?.environment ?? 'unknown'}
                      size="small"
                      variant="outlined"
                      sx={{
                        fontWeight: 700, fontSize: '0.7rem',
                        bgcolor: isDark ? alpha(theme.palette.primary.main, 0.1) : alpha(theme.palette.primary.main, 0.06),
                        borderColor: alpha(theme.palette.primary.main, 0.3),
                        color: theme.palette.primary.main,
                      }}
                    />
                  </InfoRow>
                  <InfoRow label="Overall Status">
                    <Chip
                      label={health?.status ?? 'unknown'}
                      size="small"
                      color={health?.status === 'healthy' ? 'success' : 'warning'}
                      sx={{ fontWeight: 700, fontSize: '0.7rem' }}
                    />
                  </InfoRow>
                  {health?.components &&
                    Object.entries(health.components).map(([name, status]) => (
                      <InfoRow key={name} label={name}>
                        <Chip
                          label={status}
                          size="small"
                          variant="outlined"
                          color={status === 'ok' || status === 'configured' ? 'success' : 'error'}
                          sx={{ fontWeight: 700, fontSize: '0.68rem', height: 22 }}
                        />
                      </InfoRow>
                    ))}
                </>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* ── Usage Summary ── */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={cardSx}>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={sectionHeaderSx}>
                <MemoryRounded sx={{ fontSize: 18, color: theme.palette.secondary.main }} />
                Usage Summary
              </Typography>
              {overview ? (
                <>
                  <InfoRow label="Documents" value={overview.total_documents} />
                  <InfoRow label="Indexed" value={overview.indexed_documents} />
                  <InfoRow label="Total Chunks" value={overview.total_chunks} />
                  <InfoRow label="Total Pages" value={overview.total_pages} />
                  <InfoRow label="Chat Sessions" value={overview.total_chat_sessions} />
                  <InfoRow label="Messages" value={overview.total_messages} />
                </>
              ) : (
                <LoadingSkeleton rows={4} height={36} />
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* ── Danger Zone ── */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={{ ...cardSx, borderColor: alpha(theme.palette.error.main, 0.3) }}>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={{ ...sectionHeaderSx, color: theme.palette.error.main, borderColor: alpha(theme.palette.error.main, 0.2) }}>
                <DeleteForeverRounded sx={{ fontSize: 18 }} />
                Danger Zone
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontSize: '0.8rem', lineHeight: 1.6 }}>
                Irreversible actions. Purging deletes all documents, vectors, and cached responses permanently.
              </Typography>
              <Button
                variant="outlined"
                color="error"
                startIcon={<DeleteForeverRounded />}
                onClick={() => setPurgeOpen(true)}
                size="small"
                sx={{
                  borderRadius: '6px',
                  fontSize: '0.75rem',
                  borderColor: alpha(theme.palette.error.main, 0.5),
                  '&:hover': {
                    bgcolor: alpha(theme.palette.error.main, 0.08),
                    borderColor: theme.palette.error.main,
                  },
                }}
              >
                Purge All Documents
              </Button>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* ── Dialogs ── */}
      <ConfirmDialog
        open={flushOpen}
        title="Flush Semantic Cache"
        message="This will clear all cached query-response pairs. Future queries will take longer until the cache rebuilds."
        confirmLabel="Flush"
        severity="warning"
        onConfirm={() => {
          flushMutation.mutate();
          setFlushOpen(false);
        }}
        onCancel={() => setFlushOpen(false)}
      />
      <ConfirmDialog
        open={purgeOpen}
        title="Purge All Documents"
        message="This will permanently delete ALL documents, their vector embeddings, and all cached responses. This action cannot be undone."
        confirmLabel="Purge Everything"
        severity="error"
        onConfirm={() => {
          purgeMutation.mutate();
          setPurgeOpen(false);
        }}
        onCancel={() => setPurgeOpen(false)}
      />
    </Box>
  );
}

function InfoRow({ label, value, children }: { label: string; value?: string | number; children?: ReactNode }) {
  const theme = useTheme();
  return (
    <Box sx={{
      display: 'flex',
      justifyContent: 'space-between',
      alignItems: 'center',
      py: 1.1,
      borderBottom: `1px solid ${theme.palette.divider}`,
      '&:last-child': { borderBottom: 'none' },
    }}>
      <Typography variant="body2" color="text.secondary" sx={{ textTransform: 'capitalize', fontWeight: 500, fontSize: '0.82rem' }}>
        {label}
      </Typography>
      {children || <Typography variant="body2" sx={{ fontWeight: 700, fontSize: '0.82rem' }}>{value}</Typography>}
    </Box>
  );
}
