import { Box, Card, CardContent, Typography, Button, Grid, Chip, alpha } from '@mui/material';
import { DeleteSweep } from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { useState } from 'react';
import PageHeader from '@/components/common/PageHeader';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import LoadingSkeleton from '@/components/common/LoadingSkeleton';
import { cacheApi } from '@/api/cache';
import { healthApi } from '@/api/health';
import { useTheme } from '@mui/material/styles';
import type { ReactNode } from 'react';

export default function Settings() {
  const [flushOpen, setFlushOpen] = useState(false);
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

  const flushMutation = useMutation({
    mutationFn: cacheApi.flush,
    onSuccess: () => {
      enqueueSnackbar('Cache flushed successfully', { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['cache'] });
    },
  });

  const sectionHeaderSx = {
    fontWeight: 700,
    mb: 2.5,
    pb: 1.5,
    borderBottom: `1px solid ${theme.palette.divider}`,
  };

  return (
    <Box>
      <PageHeader title="Settings" subtitle="System configuration and administration" />

      <Grid container spacing={2.5}>
        {/* Cache Management */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={sectionHeaderSx}>
                Semantic Cache (CAG)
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
                  <Box sx={{ mt: 3 }}>
                    <Button
                      variant="outlined"
                      color="error"
                      startIcon={<DeleteSweep />}
                      onClick={() => setFlushOpen(true)}
                      sx={{
                        borderColor: alpha(theme.palette.error.main, 0.5),
                        '&:hover': {
                          bgcolor: alpha(theme.palette.error.main, 0.08),
                          borderColor: theme.palette.error.main,
                        }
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

        {/* System Info */}
        <Grid size={{ xs: 12, md: 6 }}>
          <Card>
            <CardContent sx={{ p: 3 }}>
              <Typography variant="h6" sx={sectionHeaderSx}>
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
                        fontWeight: 700,
                        fontSize: '0.7rem',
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
      </Grid>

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
      <Typography variant="body2" color="text.secondary" sx={{ textTransform: 'capitalize', fontWeight: 500 }}>
        {label}
      </Typography>
      {children || <Typography variant="body2" sx={{ fontWeight: 700 }}>{value}</Typography>}
    </Box>
  );
}
