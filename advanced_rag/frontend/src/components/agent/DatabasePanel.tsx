/**
 * DatabasePanel — the "Databases" tab in the Agent sidebar.
 *
 * Lets the user (1) pick which connected databases the agent may query via
 * checkboxes (scopes `connection_ids` for /agent/run/stream), (2) browse each
 * connection's tables, and (3) view a table's data in a dialog — mirroring the
 * Database page, but embedded in the agent surface. Read-only; reuses databaseApi.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Box, Typography, Checkbox, Collapse, IconButton, CircularProgress, Tooltip,
  Dialog, DialogTitle, DialogContent, Divider,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';
import {
  StorageRounded, ExpandMoreRounded, ExpandLessRounded, TableChartRounded,
  RefreshRounded, CloseRounded, KeyboardArrowLeftRounded, KeyboardArrowRightRounded,
  AutoAwesomeRounded,
} from '@mui/icons-material';
import { useSnackbar } from 'notistack';
import {
  databaseApi, type ConnectionResponse, type TableSchema, type QueryResultResponse,
} from '@/api/database';

function cell(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'object') return JSON.stringify(v);
  const s = String(v);
  return s.length > 120 ? `${s.slice(0, 120)}…` : s;
}

// ── Table-data viewer dialog ─────────────────────────────────────────────────

function TableDataDialog({
  connId, table, onClose,
}: { connId: string; table: string; onClose: () => void }) {
  const theme = useTheme();
  const [data, setData] = useState<QueryResultResponse | null>(null);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 50;

  useEffect(() => {
    let alive = true;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const d = await databaseApi.getTableData(connId, table, { page, page_size: pageSize });
        if (alive) setData(d);
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : 'Failed to load');
      } finally {
        if (alive) setLoading(false);
      }
    };
    void load();
    return () => { alive = false; };
  }, [connId, table, page]);

  const total = data?.total_rows ?? data?.row_count ?? 0;
  const maxPage = Math.max(1, Math.ceil(total / pageSize));

  return (
    <Dialog open onClose={onClose} maxWidth="lg" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1.25 }}>
        <TableChartRounded fontSize="small" sx={{ color: theme.palette.primary.main }} />
        <Typography variant="subtitle1" sx={{ fontWeight: 600, fontFamily: 'monospace' }}>{table}</Typography>
        {!!total && <Typography variant="caption" color="text.secondary">· {total.toLocaleString()} rows</Typography>}
        <IconButton size="small" onClick={onClose} sx={{ ml: 'auto' }}><CloseRounded fontSize="small" /></IconButton>
      </DialogTitle>
      <Divider />
      <DialogContent sx={{ p: 0, minHeight: 300 }}>
        {loading && (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}><CircularProgress size={24} /></Box>
        )}
        {error && <Typography color="error.main" sx={{ p: 2 }}>{error}</Typography>}
        {!loading && !error && data && (
          <>
            <Box sx={{ overflow: 'auto', maxHeight: '60vh' }}>
              <Box component="table" sx={{ borderCollapse: 'collapse', width: '100%', fontSize: 12.5 }}>
                <Box component="thead" sx={{ position: 'sticky', top: 0, bgcolor: theme.palette.background.paper, zIndex: 1 }}>
                  <Box component="tr">
                    {data.columns.map((c) => (
                      <Box key={c} component="th" sx={{ textAlign: 'left', px: 1.25, py: 0.75, fontWeight: 600, whiteSpace: 'nowrap', borderBottom: `2px solid ${theme.palette.divider}` }}>
                        {c}
                      </Box>
                    ))}
                  </Box>
                </Box>
                <Box component="tbody">
                  {data.rows.map((r, ri) => (
                    <Box component="tr" key={ri} sx={{ '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.04) } }}>
                      {(r as unknown[]).map((v, ci) => (
                        <Box key={ci} component="td" sx={{ px: 1.25, py: 0.6, whiteSpace: 'nowrap', maxWidth: 320, overflow: 'hidden', textOverflow: 'ellipsis', borderBottom: `1px solid ${alpha(theme.palette.divider, 0.5)}` }}>
                          {cell(v)}
                        </Box>
                      ))}
                    </Box>
                  ))}
                </Box>
              </Box>
              {data.rows.length === 0 && (
                <Typography color="text.disabled" sx={{ p: 3, textAlign: 'center' }}>No rows.</Typography>
              )}
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, p: 1, borderTop: `1px solid ${theme.palette.divider}` }}>
              <Typography variant="caption" color="text.secondary">Page {page} of {maxPage}</Typography>
              <Box sx={{ ml: 'auto', display: 'flex', gap: 0.5 }}>
                <IconButton size="small" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
                  <KeyboardArrowLeftRounded fontSize="small" />
                </IconButton>
                <IconButton size="small" disabled={page >= maxPage} onClick={() => setPage((p) => Math.min(maxPage, p + 1))}>
                  <KeyboardArrowRightRounded fontSize="small" />
                </IconButton>
              </Box>
            </Box>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

// ── Panel ────────────────────────────────────────────────────────────────────

export default function DatabasePanel({
  selectedIds, onSelectionChange,
}: { selectedIds: string[]; onSelectionChange: (ids: string[]) => void }) {
  const theme = useTheme();
  const { enqueueSnackbar } = useSnackbar();
  const [conns, setConns] = useState<ConnectionResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [tables, setTables] = useState<Record<string, TableSchema[]>>({});
  const [loadingSchema, setLoadingSchema] = useState<Record<string, boolean>>({});
  const [genGlossary, setGenGlossary] = useState<Record<string, boolean>>({});
  const [viewer, setViewer] = useState<{ connId: string; table: string } | null>(null);
  const initialized = useRef(false);

  // Auto-generate the business glossary (semantic layer) for a connection — the
  // draft is saved server-side and immediately improves this DB's text-to-SQL.
  const handleGenerateGlossary = async (id: string, name: string) => {
    setGenGlossary((g) => ({ ...g, [id]: true }));
    try {
      const res = await databaseApi.generateGlossary(id);
      enqueueSnackbar(`Generated ${res.count} glossary terms for ${name}`, { variant: 'success' });
    } catch (e) {
      enqueueSnackbar(e instanceof Error ? e.message : 'Glossary generation failed', { variant: 'error' });
    } finally {
      setGenGlossary((g) => ({ ...g, [id]: false }));
    }
  };

  const loadConns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await databaseApi.listConnections();
      const list = res.connections || [];
      setConns(list);
      // Start with NOTHING selected — the user must explicitly opt a database
      // into the agent's scope. Prune any stale ids that no longer exist.
      if (!initialized.current) {
        initialized.current = true;
        const valid = new Set(list.map((c) => c.id));
        onSelectionChange(selectedIds.filter((id) => valid.has(id)));
      }
    } catch { /* ignore */ } finally { setLoading(false); }
    // selectedIds intentionally omitted: this runs once to prune, not on every change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onSelectionChange]);

  useEffect(() => { void loadConns(); }, [loadConns]);

  const toggleSel = (id: string) =>
    onSelectionChange(selectedIds.includes(id) ? selectedIds.filter((x) => x !== id) : [...selectedIds, id]);

  const toggleExpand = async (id: string) => {
    const open = !expanded[id];
    setExpanded((e) => ({ ...e, [id]: open }));
    if (open && !tables[id]) {
      setLoadingSchema((s) => ({ ...s, [id]: true }));
      try {
        const schema = await databaseApi.getSchema(id);
        setTables((t) => ({ ...t, [id]: schema.tables || [] }));
      } catch { setTables((t) => ({ ...t, [id]: [] })); }
      finally { setLoadingSchema((s) => ({ ...s, [id]: false })); }
    }
  };

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 0.5, py: 1 }}>
        <StorageRounded sx={{ fontSize: 18, color: theme.palette.text.secondary }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>Databases</Typography>
        <Tooltip title="Refresh">
          <IconButton size="small" onClick={() => void loadConns()} sx={{ ml: 'auto' }}>
            <RefreshRounded fontSize="small" />
          </IconButton>
        </Tooltip>
      </Box>
      <Typography variant="caption" color="text.disabled" sx={{ px: 0.5, pb: 0.5, display: 'block' }}>
        Checked databases are what the agent can query.
      </Typography>
      {!loading && conns.length > 0 && selectedIds.length === 0 && (
        <Typography variant="caption" sx={{ px: 0.5, pb: 0.5, display: 'block', color: 'warning.main' }}>
          Nothing selected — the agent can't query any database. Check one to enable it.
        </Typography>
      )}
      <Divider />

      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', mt: 0.5 }}>
        {loading && <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}><CircularProgress size={18} /></Box>}
        {!loading && conns.length === 0 && (
          <Typography variant="caption" color="text.disabled" sx={{ px: 1, py: 2, display: 'block' }}>
            No databases connected. Add one on the Database page.
          </Typography>
        )}
        {conns.map((c) => {
          const open = !!expanded[c.id];
          const checked = selectedIds.includes(c.id);
          return (
            <Box key={c.id}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25, px: 0.25, borderRadius: 1, '&:hover': { bgcolor: alpha(theme.palette.text.primary, 0.04) } }}>
                <Checkbox size="small" checked={checked} onChange={() => toggleSel(c.id)} sx={{ p: 0.5 }} />
                <Box sx={{ minWidth: 0, flex: 1, cursor: 'pointer' }} onClick={() => void toggleExpand(c.id)}>
                  <Typography variant="body2" noWrap sx={{ fontWeight: 500 }}>{c.name}</Typography>
                  <Typography variant="caption" color="text.disabled">{c.connector_type}</Typography>
                </Box>
                <Tooltip title="Auto-generate business glossary (semantic layer) from this schema — makes the agent's SQL smarter">
                  <span>
                    <IconButton size="small" disabled={!!genGlossary[c.id]}
                      onClick={() => void handleGenerateGlossary(c.id, c.name)}>
                      {genGlossary[c.id]
                        ? <CircularProgress size={14} />
                        : <AutoAwesomeRounded fontSize="small" sx={{ color: theme.palette.primary.main }} />}
                    </IconButton>
                  </span>
                </Tooltip>
                <IconButton size="small" onClick={() => void toggleExpand(c.id)}>
                  {open ? <ExpandLessRounded fontSize="small" /> : <ExpandMoreRounded fontSize="small" />}
                </IconButton>
              </Box>
              <Collapse in={open}>
                <Box sx={{ pl: 3, pr: 0.5, pb: 0.5 }}>
                  {loadingSchema[c.id] && <Box sx={{ py: 1 }}><CircularProgress size={14} /></Box>}
                  {!loadingSchema[c.id] && (tables[c.id]?.length ?? 0) === 0 && (
                    <Typography variant="caption" color="text.disabled" sx={{ py: 0.5, display: 'block' }}>No tables.</Typography>
                  )}
                  {(tables[c.id] || []).map((t) => (
                    <Box
                      key={t.name}
                      onClick={() => setViewer({ connId: c.id, table: t.name })}
                      sx={{
                        display: 'flex', alignItems: 'center', gap: 0.75, px: 0.75, py: 0.4, borderRadius: 1, cursor: 'pointer',
                        '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.08) },
                      }}
                    >
                      <TableChartRounded sx={{ fontSize: 14, color: theme.palette.text.disabled }} />
                      <Typography variant="body2" noWrap sx={{ flex: 1, fontFamily: 'monospace', fontSize: 12.5 }}>{t.name}</Typography>
                      {typeof t.row_count === 'number' && (
                        <Typography variant="caption" color="text.disabled">{t.row_count}</Typography>
                      )}
                    </Box>
                  ))}
                </Box>
              </Collapse>
            </Box>
          );
        })}
      </Box>

      {viewer && (
        <TableDataDialog connId={viewer.connId} table={viewer.table} onClose={() => setViewer(null)} />
      )}
    </Box>
  );
}
