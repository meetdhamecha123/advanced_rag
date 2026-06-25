/**
 * DataGrid — Premium Supabase-inspired data table.
 * Sticky header, clean column labels, smooth row hover, type badges on hover,
 * compact pagination, NULL/boolean rendering.
 */

import { useEffect, useCallback, useState } from 'react';
import {
  Box, Typography, CircularProgress, alpha, IconButton,
  Tooltip,
} from '@mui/material';
import { RefreshCw, ArrowUp, ArrowDown, Table2 } from 'lucide-react';
import { useTheme } from '@mui/material/styles';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import { databaseApi } from '@/api/database';

const PAGE_SIZE = 50;

// ── Compact pagination ─────────────────────────────────────────────────────────
function Pager({
  page, total, onChange,
}: { page: number; total: number; onChange: (p: number) => void }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  if (total <= 1) return null;

  // build page numbers to show
  const pages: (number | '…')[] = [];
  if (total <= 7) {
    for (let i = 1; i <= total; i++) pages.push(i);
  } else {
    pages.push(1);
    if (page > 3) pages.push('…');
    for (let i = Math.max(2, page - 1); i <= Math.min(total - 1, page + 1); i++) pages.push(i);
    if (page < total - 2) pages.push('…');
    pages.push(total);
  }

  const btn = (label: string | number, target: number | null, active = false, disabled = false) => (
    <Box
      key={label}
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-current={active ? 'page' : undefined}
      aria-label={typeof label === 'number' ? `Page ${label}` : String(label)}
      onClick={() => { if (target !== null && !disabled) onChange(target); }}
      onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && target !== null && !disabled) onChange(target); }}
      sx={{
        minWidth: 28, height: 26, px: 0.5,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        borderRadius: 1, cursor: disabled ? 'default' : 'pointer',
        fontFamily: 'inherit', fontSize: 11.5, fontWeight: active ? 600 : 400,
        color: active ? theme.palette.primary.main : disabled ? 'text.disabled' : 'text.secondary',
        bgcolor: active
          ? alpha(theme.palette.primary.main, 0.1)
          : 'transparent',
        border: active ? `1px solid ${alpha(theme.palette.primary.main, 0.25)}` : '1px solid transparent',
        transition: 'all 0.12s',
        outline: 'none',
        '&:hover': disabled ? {} : { bgcolor: alpha(theme.palette.text.primary, isDark ? 0.06 : 0.04), color: 'text.primary' },
        '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}`, outlineOffset: 1 },
      }}
    >
      {label}
    </Box>
  );

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25 }}>
      {btn('←', page > 1 ? page - 1 : null, false, page === 1)}
      {pages.map((p, i) =>
        p === '…'
          ? <Typography key={`e${i}`} variant="caption" sx={{ px: 0.5, color: 'text.disabled' }}>…</Typography>
          : btn(p, p as number, p === page)
      )}
      {btn('→', page < total ? page + 1 : null, false, page === total)}
    </Box>
  );
}

// ── Empty states ───────────────────────────────────────────────────────────────
function EmptyState({ icon, title, desc }: { icon: string; title: string; desc: string }) {
  const theme = useTheme();
  return (
    <Box sx={{
      height: '100%', display: 'flex', flexDirection: 'column',
      alignItems: 'center', justifyContent: 'center', gap: 1.5, p: 4,
    }}>
      <Box sx={{
        width: 56, height: 56, borderRadius: '16px',
        background: alpha(theme.palette.primary.main, 0.06),
        border: `1px solid ${alpha(theme.palette.primary.main, 0.1)}`,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        fontSize: 26,
      }}>
        {icon}
      </Box>
      <Box sx={{ textAlign: 'center', maxWidth: 240 }}>
        <Typography variant="body2" fontWeight={600} sx={{ mb: 0.5, fontSize: 13 }}>{title}</Typography>
        <Typography variant="caption" color="text.disabled" sx={{ fontSize: 11.5, lineHeight: 1.5 }}>{desc}</Typography>
      </Box>
    </Box>
  );
}

// ── Cell value renderer ────────────────────────────────────────────────────────
function CellValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return (
      <Box component="span" sx={{
        px: 0.6, py: 0.1, borderRadius: '4px', fontSize: 10.5, fontWeight: 500, fontStyle: 'normal',
        bgcolor: 'rgba(234,179,8,0.1)', color: 'rgba(234,179,8,0.7)',
        letterSpacing: 0.3,
      }}>
        NULL
      </Box>
    );
  }
  if (typeof value === 'boolean') {
    return (
      <Box component="span" sx={{
        px: 0.6, py: 0.1, borderRadius: '4px', fontSize: 10.5, fontWeight: 600,
        bgcolor: value ? 'rgba(34,197,94,0.1)' : 'rgba(239,68,68,0.1)',
        color: value ? '#22C55E' : '#EF4444',
      }}>
        {String(value)}
      </Box>
    );
  }
  return <>{String(value)}</>;
}

// ── Main DataGrid ──────────────────────────────────────────────────────────────
export default function DataGrid() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const {
    activeConnectionId, activeTable, schemas,
    tableData, setTableData, tableLoading, setTableLoading,
    setSchema,
  } = useDatabaseStore();

  const [page, setPage] = useState(1);
  const [sortCol, setSortCol] = useState<string | undefined>();
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');

  const schema = activeConnectionId ? schemas[activeConnectionId] : null;
  const tableSchema = schema?.tables.find((t) => t.name === activeTable);

  const loadData = useCallback(async (p = 1, sc?: string, sd?: string, refreshSchema = false) => {
    if (!activeConnectionId || !activeTable) return;
    setTableLoading(true);
    try {
      const result = await databaseApi.getTableData(activeConnectionId, activeTable, {
        page: p, page_size: PAGE_SIZE, sort_column: sc, sort_order: sd,
      });
      setTableData(result);
      // Optionally refresh schema (sidebar row counts) alongside data
      if (refreshSchema) {
        databaseApi.getSchema(activeConnectionId).then((s) => setSchema(activeConnectionId, s)).catch(() => {});
      }
    } catch {
      setTableData(null);
    } finally {
      setTableLoading(false);
    }
  }, [activeConnectionId, activeTable, setTableData, setTableLoading, setSchema]);

  useEffect(() => {
    if (activeTable) { setPage(1); setSortCol(undefined); loadData(1); }
  }, [activeTable, loadData]);

  const handleSort = (col: string) => {
    const dir = sortCol === col && sortDir === 'asc' ? 'desc' : 'asc';
    setSortCol(col); setSortDir(dir);
    loadData(page, col, dir);
  };

  const handlePage = (p: number) => {
    setPage(p);
    loadData(p, sortCol, sortDir);
  };

  const totalPages = tableData?.total_rows ? Math.ceil(tableData.total_rows / PAGE_SIZE) : 1;
  const totalRows = tableData ? (tableData.total_rows ?? tableData.row_count) : 0;

  // ── Empty states ──
  if (!activeConnectionId) {
    return <EmptyState icon="🔌" title="No Connection Selected" desc="Create or select a connection from the sidebar to browse data" />;
  }
  if (!activeTable) {
    return <EmptyState icon="📋" title="Select a Table" desc="Expand a connection in the sidebar and click a table to view its data" />;
  }

  const columns = tableData?.columns ?? tableSchema?.columns.map((c) => c.name) ?? [];
  const rows = tableData?.rows ?? [];

  const thBase = {
    position: 'sticky', top: 0, zIndex: 2,
    bgcolor: isDark ? '#161B22' : '#F6F8FA',
    borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
    userSelect: 'none' as const,
  };

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

      {/* ── Toolbar ── */}
      <Box sx={{
        px: 2, height: 40, display: 'flex', alignItems: 'center', gap: 1,
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'}`,
        bgcolor: isDark ? '#0D1117' : '#FFFFFF', flexShrink: 0,
      }}>
        <Table2 size={14} style={{ color: theme.palette.text.disabled, flexShrink: 0 }} />
        <Typography variant="body2" fontWeight={600} fontFamily="'JetBrains Mono', monospace" sx={{ fontSize: 12.5, color: 'text.primary' }}>
          {activeTable}
        </Typography>

        {tableData && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
            <Box sx={{
              px: 0.75, height: 20, borderRadius: '5px', display: 'flex', alignItems: 'center',
              bgcolor: alpha(theme.palette.primary.main, 0.08),
              border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`,
            }}>
              <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600, color: 'primary.main' }}>
                {totalRows.toLocaleString()} rows
              </Typography>
            </Box>
            <Box sx={{
              px: 0.75, height: 20, borderRadius: '5px', display: 'flex', alignItems: 'center',
              bgcolor: alpha('#22C55E', 0.08),
              border: `1px solid ${alpha('#22C55E', 0.2)}`,
            }}>
              <Typography variant="caption" sx={{ fontSize: 10.5, fontWeight: 600, color: '#22C55E' }}>
                {tableData.execution_time_ms.toFixed(1)}ms
              </Typography>
            </Box>
          </Box>
        )}

        <Box sx={{ flex: 1 }} />

        {tableLoading && <CircularProgress size={13} thickness={4} />}

        <Tooltip title="Refresh" arrow>
          <IconButton
            size="small" onClick={() => loadData(page, sortCol, sortDir, true)}
            aria-label="Refresh table data"
            sx={{ p: 0.5, color: 'text.disabled', '&:hover': { color: 'text.primary' } }}
          >
            <RefreshCw size={14} />
          </IconButton>
        </Tooltip>
      </Box>

      {/* ── Table body ── */}
      <Box sx={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
        {tableLoading && rows.length === 0 ? (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', gap: 1.5 }}>
            <CircularProgress size={18} />
            <Typography variant="body2" color="text.secondary" sx={{ fontSize: 12.5 }}>Loading…</Typography>
          </Box>
        ) : (
          <Box
            component="table"
            sx={{
              width: '100%', borderCollapse: 'separate', borderSpacing: 0,
              fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
              fontSize: 12,
            }}
          >
            {/* ── Head ── */}
            <Box component="thead">
              <Box component="tr">
                {/* Row # */}
                <Box component="th" sx={{
                  ...thBase, width: 48, px: 1.5, py: 0.8, textAlign: 'right',
                  borderRight: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
                }}>
                  <Typography variant="caption" sx={{ fontSize: 10, color: 'text.disabled', fontWeight: 600, letterSpacing: 0.3 }}>#</Typography>
                </Box>

                {columns.map((col) => {
                  const name = String(col);
                  const isSorted = sortCol === name;
                  const schemaCol = tableSchema?.columns.find((c) => c.name === name);

                  return (
                    <Box
                      key={name}
                      component="th"
                      onClick={() => handleSort(name)}
                      tabIndex={0}
                      onKeyDown={(e) => { if (e.key === 'Enter') handleSort(name); }}
                      aria-sort={isSorted ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}
                      sx={{
                        ...thBase,
                        px: 2, py: 0.8, textAlign: 'left', whiteSpace: 'nowrap',
                        cursor: 'pointer', transition: 'background 0.12s',
                        outline: 'none',
                        borderBottom: `1px solid ${isSorted
                          ? theme.palette.primary.main
                          : isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
                        '&:hover': { bgcolor: isDark ? '#1C2330' : '#EAECF0' },
                        '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}`, outlineOffset: -2 },
                      }}
                    >
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6 }}>
                        {schemaCol?.is_primary_key && (
                          <Box component="span" sx={{ fontSize: 10, lineHeight: 1, flexShrink: 0 }}>🔑</Box>
                        )}
                        <Typography
                          variant="caption"
                          fontWeight={isSorted ? 700 : 600}
                          sx={{ fontSize: 11.5, color: isSorted ? 'primary.main' : 'text.primary' }}
                        >
                          {name}
                        </Typography>
                        {isSorted && (
                          <Box sx={{ color: 'primary.main', display: 'flex', alignItems: 'center' }}>
                            {sortDir === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />}
                          </Box>
                        )}
                        {/* Data type — muted, right-aligned */}
                        {schemaCol?.data_type && (
                          <Typography variant="caption" sx={{
                            ml: 'auto', fontSize: 9.5,
                            color: 'text.disabled', fontWeight: 400,
                            opacity: 0.6,
                          }}>
                            {schemaCol.data_type.split('(')[0].toLowerCase()}
                          </Typography>
                        )}
                      </Box>
                    </Box>
                  );
                })}
              </Box>
            </Box>

            {/* ── Body ── */}
            <Box component="tbody">
              {rows.map((row, ri) => (
                <Box
                  key={ri}
                  component="tr"
                  sx={{
                    transition: 'background 0.08s',
                    '&:hover > td': {
                      bgcolor: alpha(theme.palette.primary.main, isDark ? 0.05 : 0.03),
                    },
                  }}
                >
                  {/* Row number */}
                  <Box component="td" sx={{
                    px: 1.5, py: 0.6, textAlign: 'right',
                    fontSize: 10.5, color: 'text.disabled', fontFamily: 'monospace',
                    borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)'}`,
                    bgcolor: isDark ? 'rgba(255,255,255,0.015)' : 'rgba(0,0,0,0.01)',
                    borderRight: `1px solid ${isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.05)'}`,
                    userSelect: 'none',
                  }}>
                    {(page - 1) * PAGE_SIZE + ri + 1}
                  </Box>

                  {row.map((cell, ci) => (
                    <Box
                      key={ci}
                      component="td"
                      title={cell !== null && cell !== undefined ? String(cell) : 'NULL'}
                      sx={{
                        px: 2, py: 0.65,
                        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)'}`,
                        maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                        fontSize: 12, lineHeight: 1.5,
                        color: cell === null ? 'text.disabled' : 'text.primary',
                        transition: 'background 0.08s',
                      }}
                    >
                      <CellValue value={cell} />
                    </Box>
                  ))}
                </Box>
              ))}
            </Box>
          </Box>
        )}
      </Box>

      {/* ── Pagination footer ── */}
      {tableData && (
        <Box sx={{
          px: 2, height: 40,
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)'}`,
          bgcolor: isDark ? '#0D1117' : '#FFFFFF', flexShrink: 0,
        }}>
          <Typography variant="caption" color="text.disabled" sx={{ fontSize: 11 }}>
            {totalRows.toLocaleString()} total rows
            {sortCol && (
              <Box component="span" sx={{ ml: 1, color: 'primary.main', fontWeight: 600 }}>
                · sorted by {sortCol} {sortDir === 'asc' ? '↑' : '↓'}
              </Box>
            )}
          </Typography>
          <Pager page={page} total={totalPages} onChange={handlePage} />
        </Box>
      )}
    </Box>
  );
}
