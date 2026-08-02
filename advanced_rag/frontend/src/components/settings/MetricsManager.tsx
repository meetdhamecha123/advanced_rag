/**
 * MetricsManager — certified metrics editor (the governed semantic layer).
 *
 * A glossary term is prose the model still has to translate into SQL. A CERTIFIED
 * METRIC is the SQL itself, plus the rules that silently produce wrong numbers when
 * they're missed:
 *   • filters — e.g. exclude refunds. Drop it and the total is quietly too high.
 *   • grain   — what one row means. Ignore it and a join double-counts.
 * With a metric defined, "revenue" compiles to the same expression every time instead
 * of being re-derived per question (which is how you get inventory value returned as
 * revenue — an answer that looks perfectly plausible and is completely wrong).
 */
import { useState } from 'react';
import {
  Box, Card, CardContent, Typography, Button, IconButton, TextField, MenuItem,
  Chip, Tooltip, CircularProgress, Collapse, alpha,
} from '@mui/material';
import {
  AddRounded, DeleteOutlineRounded, EditRounded, CloseRounded,
  VerifiedRounded, ExpandMoreRounded,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { databaseApi, type CertifiedMetricInput } from '@/api/database';
import { useSectionStyles } from './sectionStyles';

const EMPTY: CertifiedMetricInput = {
  name: '', sql_expr: '', base_table: '', joins: '', filters: '',
  grain: '', synonyms: '', description: '',
};

export default function MetricsManager() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();

  const [connId, setConnId] = useState('');
  const [form, setForm] = useState<CertifiedMetricInput | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);

  const { data: conns } = useQuery({
    queryKey: ['db', 'connections'],
    queryFn: databaseApi.listConnections,
  });
  const connections = conns?.connections ?? [];
  const activeConn = connId || connections[0]?.id || '';

  const { data, isLoading } = useQuery({
    queryKey: ['db', 'metrics', activeConn],
    queryFn: () => databaseApi.getMetrics(activeConn),
    enabled: !!activeConn,
  });
  const metrics = data?.metrics ?? [];

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ['db', 'metrics', activeConn] });

  const save = useMutation({
    mutationFn: (m: CertifiedMetricInput) => databaseApi.upsertMetric(activeConn, m),
    onSuccess: (_r, m) => {
      enqueueSnackbar(`Certified "${m.name}"`, { variant: 'success' });
      setForm(null);
      invalidate();
    },
    onError: (e: Error) => enqueueSnackbar(e.message, { variant: 'error' }),
  });

  const remove = useMutation({
    mutationFn: (name: string) => databaseApi.deleteMetric(activeConn, name),
    onSuccess: () => { enqueueSnackbar('Metric removed', { variant: 'info' }); invalidate(); },
    onError: (e: Error) => enqueueSnackbar(e.message, { variant: 'error' }),
  });

  const field = (
    label: string, key: keyof CertifiedMetricInput,
    placeholder: string, helper?: string, required = false,
  ) => (
    <TextField
      size="small" fullWidth label={label} required={required}
      value={form?.[key] ?? ''} placeholder={placeholder} helperText={helper}
      onChange={(e) => setForm((f) => (f ? { ...f, [key]: e.target.value } : f))}
      sx={{ '& .MuiInputBase-input': { fontSize: 13, fontFamily: key === 'sql_expr' || key === 'joins' || key === 'filters' ? 'monospace' : undefined } }}
    />
  );

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <VerifiedRounded sx={{ fontSize: 18, color: theme.palette.success.main }} />
          Certified Metrics
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 2 }}>
          Authoritative SQL for your business terms. The agent must use these instead of
          inventing its own formula — so “revenue” always means the same thing.
        </Typography>

        <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mb: 2, flexWrap: 'wrap' }}>
          <TextField
            select size="small" label="Database" value={activeConn}
            onChange={(e) => { setConnId(e.target.value); setForm(null); }}
            sx={{ minWidth: 220 }}
          >
            {connections.map((c) => (
              <MenuItem key={c.id} value={c.id} sx={{ fontSize: 13 }}>{c.name}</MenuItem>
            ))}
          </TextField>
          <Box sx={{ flex: 1 }} />
          <Button
            size="small" variant="outlined" startIcon={<AddRounded />}
            disabled={!activeConn || !!form}
            onClick={() => setForm({ ...EMPTY })}
            sx={{ textTransform: 'none' }}
          >
            Add metric
          </Button>
        </Box>

        {/* Editor */}
        <Collapse in={!!form}>
          <Box sx={{
            p: 2, mb: 2, borderRadius: 2,
            border: `1px solid ${theme.palette.divider}`,
            bgcolor: alpha(theme.palette.primary.main, isDark ? 0.06 : 0.03),
            display: 'flex', flexDirection: 'column', gap: 1.5,
          }}>
            <Box sx={{ display: 'flex', gap: 1.5 }}>
              {field('Name', 'name', 'revenue', 'The business term users say', true)}
              {field('Synonyms', 'synonyms', 'sales, turnover', 'Comma-separated')}
            </Box>
            {field('SQL expression', 'sql_expr', 'SUM(od.UnitPrice * od.Quantity * (1 - od.Discount))',
              'The authoritative formula — this is what gets used', true)}
            <Box sx={{ display: 'flex', gap: 1.5 }}>
              {field('Base table', 'base_table', '"Order Details" od')}
              {field('Joins', 'joins', 'JOIN Orders o ON o.OrderID = od.OrderID')}
            </Box>
            <Box sx={{ display: 'flex', gap: 1.5 }}>
              {field('Required filters', 'filters', "o.Status <> 'refunded'",
                'Omitting these silently changes the number')}
              {field('Grain', 'grain', 'one row per order line',
                'What one row means — prevents double-counting')}
            </Box>
            {field('Note', 'description', 'Net revenue AFTER discounts. Never use UnitPrice*Quantity alone.')}
            <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
              <Button size="small" onClick={() => setForm(null)} startIcon={<CloseRounded />}
                sx={{ textTransform: 'none' }}>
                Cancel
              </Button>
              <Button
                size="small" variant="contained"
                disabled={!form?.name?.trim() || !form?.sql_expr?.trim() || save.isPending}
                onClick={() => form && save.mutate(form)}
                sx={{ textTransform: 'none' }}
              >
                {save.isPending ? <CircularProgress size={16} /> : 'Certify'}
              </Button>
            </Box>
          </Box>
        </Collapse>

        {/* List */}
        {isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
            <CircularProgress size={20} />
          </Box>
        ) : metrics.length === 0 ? (
          <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
            No certified metrics yet — the agent will infer formulas from the schema,
            which is where silently-wrong numbers come from.
          </Typography>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            {metrics.map((m) => (
              <Box key={m.name} sx={{
                border: `1px solid ${theme.palette.divider}`, borderRadius: 1.5, overflow: 'hidden',
              }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 1.5, py: 1 }}>
                  <VerifiedRounded sx={{ fontSize: 16, color: theme.palette.success.main }} />
                  <Typography sx={{ fontSize: 13.5, fontWeight: 700 }}>{m.name}</Typography>
                  {m.synonyms && (
                    <Chip size="small" variant="outlined" label={m.synonyms}
                      sx={{ height: 20, fontSize: 10.5 }} />
                  )}
                  <Box sx={{ flex: 1 }} />
                  <Tooltip title="Edit">
                    <IconButton size="small" onClick={() => setForm({
                      name: m.name, sql_expr: m.sql_expr, base_table: m.base_table ?? '',
                      joins: m.joins ?? '', filters: m.filters ?? '', grain: m.grain ?? '',
                      synonyms: m.synonyms ?? '', description: m.description ?? '',
                    })}>
                      <EditRounded sx={{ fontSize: 16 }} />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Remove">
                    <IconButton size="small" onClick={() => remove.mutate(m.name)}>
                      <DeleteOutlineRounded sx={{ fontSize: 16 }} />
                    </IconButton>
                  </Tooltip>
                  <IconButton size="small"
                    onClick={() => setExpanded(expanded === m.name ? null : m.name)}>
                    <ExpandMoreRounded sx={{
                      fontSize: 18,
                      transform: expanded === m.name ? 'rotate(180deg)' : 'none',
                      transition: 'transform .15s',
                    }} />
                  </IconButton>
                </Box>
                <Box sx={{ px: 1.5, pb: 1 }}>
                  <Typography sx={{ fontFamily: 'monospace', fontSize: 11.5, color: 'text.secondary' }}>
                    {m.sql_expr}
                  </Typography>
                </Box>
                <Collapse in={expanded === m.name}>
                  <Box sx={{
                    px: 1.5, py: 1, borderTop: `1px solid ${theme.palette.divider}`,
                    display: 'flex', flexDirection: 'column', gap: 0.4,
                  }}>
                    {m.base_table && <Detail k="FROM" v={m.base_table} />}
                    {m.joins && <Detail k="JOIN" v={m.joins} />}
                    {m.filters && <Detail k="FILTER" v={m.filters} />}
                    {m.grain && <Detail k="GRAIN" v={m.grain} />}
                    {m.description && <Detail k="NOTE" v={m.description} />}
                  </Box>
                </Collapse>
              </Box>
            ))}
          </Box>
        )}
      </CardContent>
    </Card>
  );
}

function Detail({ k, v }: { k: string; v: string }) {
  return (
    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace', fontSize: 11 }}>
      <b>{k}:</b> {v}
    </Typography>
  );
}
