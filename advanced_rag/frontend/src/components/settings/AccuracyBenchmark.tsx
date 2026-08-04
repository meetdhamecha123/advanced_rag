/**
 * AccuracyBenchmark — measured NL2SQL accuracy on YOUR schema.
 *
 * Vendors claim 85%+; measured accuracy on real enterprise schemas is far lower. The
 * only honest number is one measured on the schema in front of you, so this runs a
 * suite of question→expected-result cases through the real agent and scores it by
 * EXECUTION MATCH (run both, compare the result sets) rather than SQL string equality —
 * many different SQL strings are equally correct.
 *
 * Label your runs (e.g. "baseline" vs "with-metrics") to see whether a change actually
 * helped instead of assuming it did.
 */
import { useState } from 'react';
import {
  Box, Card, CardContent, Typography, Button, IconButton, TextField, MenuItem,
  Chip, Tooltip, CircularProgress, Collapse, LinearProgress, alpha,
} from '@mui/material';
import {
  AddRounded, DeleteOutlineRounded, PlayArrowRounded, CloseRounded,
  FactCheckRounded, CheckCircleRounded, CancelRounded, ErrorOutlineRounded,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { databaseApi, type EvalCaseInput, type EvalRunResult } from '@/api/database';
import { useSectionStyles } from './sectionStyles';
import { parseUtc } from '@/utils/formatters';

const EMPTY: EvalCaseInput = { question: '', expected_sql: '', expected_value: '', tags: '' };

export default function AccuracyBenchmark() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();

  const [connId, setConnId] = useState('');
  const [form, setForm] = useState<EvalCaseInput | null>(null);
  const [label, setLabel] = useState('run');
  const [result, setResult] = useState<EvalRunResult | null>(null);

  const { data: conns } = useQuery({
    queryKey: ['db', 'connections'],
    queryFn: databaseApi.listConnections,
  });
  const connections = conns?.connections ?? [];
  const activeConn = connId || connections[0]?.id || '';

  const { data: caseData } = useQuery({
    queryKey: ['db', 'evalCases', activeConn],
    queryFn: () => databaseApi.getEvalCases(activeConn),
    enabled: !!activeConn,
  });
  const cases = caseData?.cases ?? [];

  const { data: runData } = useQuery({
    queryKey: ['db', 'evalRuns', activeConn],
    queryFn: () => databaseApi.getEvalRuns(activeConn),
    enabled: !!activeConn,
  });
  const runs = runData?.runs ?? [];

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['db', 'evalCases', activeConn] });
    queryClient.invalidateQueries({ queryKey: ['db', 'evalRuns', activeConn] });
  };

  const addCase = useMutation({
    mutationFn: (c: EvalCaseInput) => databaseApi.addEvalCase(activeConn, c),
    onSuccess: () => { enqueueSnackbar('Case added', { variant: 'success' }); setForm(null); invalidate(); },
    onError: (e: Error) => enqueueSnackbar(e.message, { variant: 'error' }),
  });

  const delCase = useMutation({
    mutationFn: (id: number) => databaseApi.deleteEvalCase(activeConn, id),
    onSuccess: invalidate,
  });

  const run = useMutation({
    mutationFn: () => databaseApi.runEval(activeConn, label || 'run'),
    onSuccess: (r) => {
      setResult(r);
      if (r.ok) {
        enqueueSnackbar(`${r.accuracy}% (${r.passed}/${(r.passed ?? 0) + (r.failed ?? 0)})`,
          { variant: (r.accuracy ?? 0) >= 80 ? 'success' : 'warning' });
      } else {
        enqueueSnackbar(r.error || 'Run failed', { variant: 'error' });
      }
      invalidate();
    },
    onError: (e: Error) => enqueueSnackbar(e.message, { variant: 'error' }),
  });

  const scored = (result?.passed ?? 0) + (result?.failed ?? 0);

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <FactCheckRounded sx={{ fontSize: 18, color: theme.palette.info.main }} />
          Accuracy Benchmark
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 2 }}>
          Measure real NL2SQL accuracy on this database. Cases are scored by running both
          the expected and generated SQL and comparing results — not by string matching.
        </Typography>

        <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mb: 2, flexWrap: 'wrap' }}>
          <TextField
            select size="small" label="Database" value={activeConn}
            onChange={(e) => { setConnId(e.target.value); setResult(null); }}
            sx={{ minWidth: 200 }}
          >
            {connections.map((c) => (
              <MenuItem key={c.id} value={c.id} sx={{ fontSize: 13 }}>{c.name}</MenuItem>
            ))}
          </TextField>
          <TextField
            size="small" label="Run label" value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="baseline" sx={{ width: 150 }}
          />
          <Box sx={{ flex: 1 }} />
          <Button
            size="small" variant="outlined" startIcon={<AddRounded />}
            disabled={!activeConn || !!form} onClick={() => setForm({ ...EMPTY })}
            sx={{ textTransform: 'none' }}
          >
            Add case
          </Button>
          <Button
            size="small" variant="contained" startIcon={<PlayArrowRounded />}
            disabled={!activeConn || cases.length === 0 || run.isPending}
            onClick={() => run.mutate()}
            sx={{ textTransform: 'none' }}
          >
            {run.isPending ? 'Running…' : `Run suite (${cases.length})`}
          </Button>
        </Box>

        {run.isPending && (
          <Box sx={{ mb: 2 }}>
            <LinearProgress />
            <Typography variant="caption" color="text.secondary">
              Each case runs through the full agent — this takes ~10s per case.
            </Typography>
          </Box>
        )}

        {/* Add-case editor */}
        <Collapse in={!!form}>
          <Box sx={{
            p: 2, mb: 2, borderRadius: 2, border: `1px solid ${theme.palette.divider}`,
            bgcolor: alpha(theme.palette.info.main, isDark ? 0.06 : 0.03),
            display: 'flex', flexDirection: 'column', gap: 1.5,
          }}>
            <TextField
              size="small" fullWidth label="Question" required
              placeholder="What is total revenue?"
              value={form?.question ?? ''}
              onChange={(e) => setForm((f) => (f ? { ...f, question: e.target.value } : f))}
            />
            <TextField
              size="small" fullWidth label="Expected SQL (gold)"
              placeholder='SELECT SUM(...) FROM "Order Details"'
              helperText="Its RESULT is what gets compared — not the string itself"
              value={form?.expected_sql ?? ''}
              onChange={(e) => setForm((f) => (f ? { ...f, expected_sql: e.target.value } : f))}
              sx={{ '& .MuiInputBase-input': { fontFamily: 'monospace', fontSize: 12.5 } }}
            />
            <Box sx={{ display: 'flex', gap: 1.5 }}>
              <TextField
                size="small" fullWidth label="…or expected value"
                placeholder="91" helperText="For scalar answers, if you have no gold SQL"
                value={form?.expected_value ?? ''}
                onChange={(e) => setForm((f) => (f ? { ...f, expected_value: e.target.value } : f))}
              />
              <TextField
                size="small" fullWidth label="Tags" placeholder="metric, join"
                value={form?.tags ?? ''}
                onChange={(e) => setForm((f) => (f ? { ...f, tags: e.target.value } : f))}
              />
            </Box>
            <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
              <Button size="small" startIcon={<CloseRounded />} onClick={() => setForm(null)}
                sx={{ textTransform: 'none' }}>Cancel</Button>
              <Button
                size="small" variant="contained"
                disabled={!form?.question?.trim()
                  || (!form?.expected_sql?.trim() && !form?.expected_value?.trim())
                  || addCase.isPending}
                onClick={() => form && addCase.mutate(form)}
                sx={{ textTransform: 'none' }}
              >
                Add
              </Button>
            </Box>
          </Box>
        </Collapse>

        {/* Latest result */}
        {result?.ok && (
          <Box sx={{
            p: 2, mb: 2, borderRadius: 2,
            border: `1px solid ${alpha(
              (result.accuracy ?? 0) >= 80 ? theme.palette.success.main : theme.palette.warning.main, 0.4)}`,
            bgcolor: alpha(
              (result.accuracy ?? 0) >= 80 ? theme.palette.success.main : theme.palette.warning.main,
              isDark ? 0.08 : 0.05),
          }}>
            <Typography sx={{ fontSize: 22, fontWeight: 800 }}>
              {result.accuracy}%
              <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
                {result.passed}/{scored} passed
                {result.errored ? ` · ${result.errored} errored` : ''}
                {result.elapsed_s ? ` · ${result.elapsed_s}s` : ''}
              </Typography>
            </Typography>
            <Box sx={{ mt: 1, display: 'flex', flexDirection: 'column', gap: 0.5 }}>
              {(result.details ?? []).map((d) => (
                <Box key={d.id} sx={{ display: 'flex', gap: 0.75, alignItems: 'flex-start' }}>
                  {d.status === 'pass'
                    ? <CheckCircleRounded sx={{ fontSize: 15, color: 'success.main', mt: 0.2 }} />
                    : d.status === 'fail'
                      ? <CancelRounded sx={{ fontSize: 15, color: 'error.main', mt: 0.2 }} />
                      : <ErrorOutlineRounded sx={{ fontSize: 15, color: 'warning.main', mt: 0.2 }} />}
                  <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ fontSize: 12.5 }}>{d.question}</Typography>
                    {d.reason && (
                      <Typography variant="caption" color="text.secondary">{d.reason}</Typography>
                    )}
                    {d.status !== 'pass' && d.generated_sql && (
                      <Typography variant="caption" sx={{
                        display: 'block', fontFamily: 'monospace', fontSize: 10.5,
                        color: 'text.disabled', wordBreak: 'break-all',
                      }}>
                        got: {d.generated_sql.slice(0, 160)}
                      </Typography>
                    )}
                  </Box>
                </Box>
              ))}
            </Box>
          </Box>
        )}

        {/* Cases */}
        {cases.length === 0 ? (
          <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
            No cases yet. Add 20–50 covering joins, filters and time windows for a
            number you can actually stand behind.
          </Typography>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5, mb: 2 }}>
            {cases.map((c) => (
              <Box key={c.id} sx={{
                display: 'flex', alignItems: 'center', gap: 1, px: 1.25, py: 0.75,
                border: `1px solid ${theme.palette.divider}`, borderRadius: 1.5,
              }}>
                <Typography sx={{ fontSize: 12.5, flex: 1, minWidth: 0 }}>{c.question}</Typography>
                {c.tags && <Chip size="small" variant="outlined" label={c.tags}
                  sx={{ height: 19, fontSize: 10 }} />}
                <Tooltip title="Delete case">
                  <IconButton size="small" onClick={() => delCase.mutate(c.id)}>
                    <DeleteOutlineRounded sx={{ fontSize: 15 }} />
                  </IconButton>
                </Tooltip>
              </Box>
            ))}
          </Box>
        )}

        {/* History — the regression guard */}
        {runs.length > 0 && (
          <Box>
            <Typography variant="caption" color="text.secondary"
              sx={{ display: 'block', mb: 0.5, fontWeight: 700 }}>
              RUN HISTORY
            </Typography>
            {runs.map((r) => (
              <Box key={r.id} sx={{
                display: 'flex', alignItems: 'center', gap: 1, py: 0.4,
                borderBottom: `1px solid ${alpha(theme.palette.divider, 0.6)}`,
              }}>
                <Chip size="small" label={r.label || 'run'} variant="outlined"
                  sx={{ height: 19, fontSize: 10 }} />
                <Typography sx={{ fontSize: 12.5, fontWeight: 700, minWidth: 52 }}>
                  {r.accuracy}%
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {r.passed}/{r.passed + r.failed}
                  {r.errored ? ` · ${r.errored} err` : ''}
                </Typography>
                <Box sx={{ flex: 1 }} />
                <Typography variant="caption" color="text.disabled">
                  {parseUtc(r.created_at).toLocaleString()}
                </Typography>
              </Box>
            ))}
          </Box>
        )}
      </CardContent>
    </Card>
  );
}
