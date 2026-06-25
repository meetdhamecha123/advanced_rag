/**
 * ConnectionList — Premium VS Code/Linear-inspired sidebar.
 * Connections with nested table trees, checkboxes, smooth animations.
 */

import { useState } from 'react';
import {
  Box, Typography, IconButton, Tooltip, CircularProgress,
  alpha, Collapse, Checkbox,
} from '@mui/material';
import { Plus, RotateCcw, Trash2, ChevronRight, ChevronDown, Table2, Database } from 'lucide-react';
import { useTheme } from '@mui/material/styles';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { databaseApi } from '@/api/database';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import { useSnackbar } from 'notistack';
import { getDbMeta } from './dbTypesMeta';

// ── Single Connection Node ─────────────────────────────────────────────────────
function ConnectionNode({ conn }: { conn: { id: string; name: string; connector_type: string } }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const qc = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [hovered, setHovered] = useState(false);

  const {
    activeConnectionId, setActiveConnection,
    selectedConnectionIds, toggleConnection,
    schemas, setSchema, setActiveTable,
  } = useDatabaseStore();

  const isActive = conn.id === activeConnectionId;
  const isSelected = selectedConnectionIds.includes(conn.id);
  const meta = getDbMeta(conn.connector_type);
  const schema = schemas[conn.id];
  const DbIcon = meta.icon;

  const deleteMut = useMutation({
    mutationFn: databaseApi.deleteConnection,
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: ['db-connections'] });
      if (activeConnectionId === id) setActiveConnection(null);
      enqueueSnackbar('Connection removed', { variant: 'info' });
    },
  });

  const handleExpand = async () => {
    const next = !expanded;
    setExpanded(next);
    if (next) setActiveConnection(conn.id);
    if (next && !schema) {
      try {
        const s = await databaseApi.getSchema(conn.id);
        setSchema(conn.id, s);
      } catch (e: unknown) {
        enqueueSnackbar(`Schema load failed: ${(e as Error).message}`, { variant: 'error' });
      }
    }
  };

  /** Re-fetch schema from the live DB (fresh row counts). */
  const handleRefreshSchema = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      const s = await databaseApi.getSchema(conn.id);
      setSchema(conn.id, s);
      enqueueSnackbar('Schema refreshed', { variant: 'success' });
    } catch (err: unknown) {
      enqueueSnackbar(`Refresh failed: ${(err as Error).message}`, { variant: 'error' });
    }
  };

  return (
    <Box>
      {/* Connection Row */}
      <Box
        role="treeitem"
        aria-expanded={expanded}
        aria-selected={isActive}
        tabIndex={0}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') handleExpand(); }}
        onClick={handleExpand}
        sx={{
          display: 'flex', alignItems: 'center', gap: 0.5,
          px: 1.5, py: 0.8, cursor: 'pointer',
          borderRadius: 0,
          borderLeft: `2px solid ${isActive ? meta.color : 'transparent'}`,
          bgcolor: isActive
            ? alpha(meta.color, isDark ? 0.08 : 0.06)
            : hovered ? alpha(theme.palette.text.primary, isDark ? 0.04 : 0.03) : 'transparent',
          transition: 'all 0.12s ease',
          outline: 'none',
          '&:focus-visible': {
            outline: `2px solid ${theme.palette.primary.main}`,
            outlineOffset: -2,
          },
        }}
      >
        {/* Multi-select checkbox */}
        <Checkbox
          checked={isSelected}
          onClick={(e) => { e.stopPropagation(); toggleConnection(conn.id); }}
          size="small"
          aria-label={`Select ${conn.name}`}
          sx={{
            p: 0.25, mr: 0.25, flexShrink: 0,
            color: isDark ? 'rgba(255,255,255,0.2)' : 'rgba(0,0,0,0.2)',
            '&.Mui-checked': { color: meta.color },
            '& .MuiSvgIcon-root': { fontSize: 15 },
          }}
        />

        {/* Chevron */}
        <Box sx={{ flexShrink: 0, color: 'text.disabled', display: 'flex', width: 14 }}>
          {expanded
            ? <ChevronDown size={13} />
            : <ChevronRight size={13} />
          }
        </Box>

        {/* DB icon */}
        <Box sx={{
          width: 24, height: 24, borderRadius: '6px', flexShrink: 0,
          bgcolor: alpha(meta.color, isDark ? 0.18 : 0.12),
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          border: `1px solid ${alpha(meta.color, 0.25)}`,
        }}>
          <DbIcon size={13} />
        </Box>

        {/* Name + meta */}
        <Box sx={{ flex: 1, minWidth: 0, ml: 0.5 }}>
          <Typography
            variant="body2"
            noWrap
            fontWeight={isActive ? 600 : 450}
            sx={{
              fontSize: 12.5,
              color: isActive ? 'text.primary' : 'text.secondary',
              lineHeight: 1.3,
            }}
          >
            {conn.name}
          </Typography>
          <Typography variant="caption" noWrap sx={{ fontSize: 10, color: alpha(meta.color, 0.7), fontWeight: 500 }}>
            {meta.label}
            {schema ? ` · ${schema.tables.length} tables` : ''}
          </Typography>
        </Box>

        {/* Delete — appears on hover */}
        {hovered && (
          <Box sx={{ display: 'flex', gap: 0.25 }}>
            <Tooltip title="Refresh schema" arrow placement="top">
              <IconButton
                size="small"
                onClick={handleRefreshSchema}
                aria-label="Refresh schema"
                sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'primary.main' }, flexShrink: 0 }}
              >
                <RotateCcw size={11} />
              </IconButton>
            </Tooltip>
            <Tooltip title="Remove connection" arrow placement="right">
              <IconButton
                size="small"
                onClick={(e) => { e.stopPropagation(); deleteMut.mutate(conn.id); }}
                disabled={deleteMut.isPending}
                aria-label="Delete connection"
                sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'error.main' }, flexShrink: 0 }}
              >
                {deleteMut.isPending
                  ? <CircularProgress size={10} />
                  : <Trash2 size={12} />
                }
              </IconButton>
            </Tooltip>
          </Box>
        )}
      </Box>

      {/* Table Tree */}
      <Collapse in={expanded} unmountOnExit>
        <Box
          role="group"
          sx={{
            ml: 5.5,
            borderLeft: `1px solid ${alpha(meta.color, isDark ? 0.2 : 0.15)}`,
            pb: 0.5,
          }}
        >
          {!schema ? (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 1.5, py: 1 }}>
              <CircularProgress size={11} />
              <Typography variant="caption" color="text.disabled" sx={{ fontSize: 10.5 }}>
                Loading schema…
              </Typography>
            </Box>
          ) : schema.tables.length === 0 ? (
            <Typography variant="caption" color="text.disabled" sx={{ px: 1.5, py: 0.75, fontSize: 10.5, display: 'block' }}>
              No tables found
            </Typography>
          ) : (
            schema.tables.map((table) => (
              <Box
                key={table.name}
                role="treeitem"
                tabIndex={0}
                onClick={(e) => { e.stopPropagation(); setActiveConnection(conn.id); setActiveTable(table.name); }}
                onKeyDown={(e) => { if (e.key === 'Enter') { setActiveConnection(conn.id); setActiveTable(table.name); } }}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.75,
                  px: 1.5, py: 0.55, cursor: 'pointer',
                  color: 'text.secondary',
                  transition: 'all 0.1s',
                  outline: 'none',
                  '&:hover': {
                    color: 'text.primary',
                    bgcolor: alpha(meta.color, isDark ? 0.06 : 0.04),
                  },
                  '&:focus-visible': { outline: `1px solid ${theme.palette.primary.main}` },
                }}
              >
                <Table2 size={11} style={{ flexShrink: 0, color: alpha(meta.color, 0.5) }} />
                <Typography
                  variant="caption"
                  noWrap
                  fontFamily="'JetBrains Mono', monospace"
                  sx={{ flex: 1, fontSize: 11, letterSpacing: 0 }}
                >
                  {table.name}
                </Typography>
                {table.row_count !== undefined && (
                  <Typography variant="caption" sx={{
                    fontSize: 9.5, color: 'text.disabled',
                    bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)',
                    px: 0.6, borderRadius: 0.75, fontFamily: 'monospace',
                  }}>
                    {table.row_count >= 1000
                      ? `${(table.row_count / 1000).toFixed(1)}k`
                      : table.row_count}
                  </Typography>
                )}
              </Box>
            ))
          )}
        </Box>
      </Collapse>
    </Box>
  );
}

// ── Main ConnectionList ─────────────────────────────────────────────────────────
export default function ConnectionList() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { setConnectionDialogOpen, selectedConnectionIds, deselectAllConnections, clearSchemas } = useDatabaseStore();

  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['db-connections'],
    queryFn: () => databaseApi.listConnections(),
    refetchInterval: 30_000,
  });

  const connections = data?.connections ?? [];

  return (
    <Box
      role="tree"
      aria-label="Database connections"
      sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}
    >
      {/* ── Section Header ── */}
      <Box sx={{
        px: 1.5, py: 1,
        display: 'flex', alignItems: 'center', gap: 0.5,
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
        flexShrink: 0,
      }}>
        <Database size={12} style={{ color: theme.palette.text.disabled, flexShrink: 0 }} />
        <Typography
          variant="caption"
          fontWeight={600}
          sx={{ flex: 1, fontSize: 10.5, color: 'text.disabled', textTransform: 'uppercase', letterSpacing: 0.7 }}
        >
          Connections
        </Typography>

        {selectedConnectionIds.length > 0 && (
          <Tooltip title="Deselect all" arrow>
            <Box
              onClick={deselectAllConnections}
              role="button"
              tabIndex={0}
              sx={{
                fontSize: 10, color: 'primary.main', cursor: 'pointer', fontWeight: 600,
                px: 0.75, py: 0.25, borderRadius: 1,
                '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.08) },
                '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
              }}
            >
              {selectedConnectionIds.length} ×
            </Box>
          </Tooltip>
        )}

        <Tooltip title="Refresh" arrow>
          <IconButton
            size="small"
            onClick={() => { clearSchemas(); refetch(); }}
            aria-label="Refresh connections"
            sx={{
              p: 0.4, color: 'text.disabled',
              '&:hover': { color: 'text.secondary' },
              animation: isFetching ? 'spin 1s linear infinite' : 'none',
              '@keyframes spin': { to: { transform: 'rotate(360deg)' } },
            }}
          >
            <RotateCcw size={13} />
          </IconButton>
        </Tooltip>

        <Tooltip title="New connection" arrow>
          <IconButton
            size="small"
            onClick={() => setConnectionDialogOpen(true)}
            aria-label="Add new connection"
            sx={{
              p: 0.4, borderRadius: 1,
              color: theme.palette.primary.main,
              bgcolor: alpha(theme.palette.primary.main, 0.08),
              '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.15) },
            }}
          >
            <Plus size={13} />
          </IconButton>
        </Tooltip>
      </Box>

      {/* ── Connection list ── */}
      <Box sx={{ flex: 1, overflowY: 'auto', py: 0.5 }}>
        {isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', pt: 4 }}>
            <CircularProgress size={18} />
          </Box>
        ) : connections.length === 0 ? (
          <Box sx={{ px: 2, pt: 4, textAlign: 'center' }}>
            <Box sx={{
              width: 40, height: 40, borderRadius: '12px', mx: 'auto', mb: 1.5,
              bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              border: `1px dashed ${isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)'}`,
            }}>
              <Database size={18} style={{ color: theme.palette.text.disabled }} />
            </Box>
            <Typography variant="caption" color="text.disabled" sx={{ display: 'block', fontSize: 11.5, mb: 0.5 }}>
              No connections yet
            </Typography>
            <Typography variant="caption" color="text.disabled" sx={{ display: 'block', fontSize: 10.5, mb: 2 }}>
              Connect to a SQLite, CSV, or Parquet file
            </Typography>
            <Box
              role="button"
              tabIndex={0}
              onClick={() => setConnectionDialogOpen(true)}
              sx={{
                px: 2, py: 0.75, borderRadius: 1.5, cursor: 'pointer', display: 'inline-flex',
                alignItems: 'center', gap: 0.5,
                border: `1px dashed ${alpha(theme.palette.primary.main, 0.4)}`,
                color: 'primary.main',
                '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.06), borderStyle: 'solid' },
                '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
                transition: 'all 0.15s',
              }}
            >
              <Plus size={12} />
              <Typography variant="caption" fontWeight={600} sx={{ fontSize: 11.5 }}>
                Add Connection
              </Typography>
            </Box>
          </Box>
        ) : (
          connections.map((conn) => (
            <ConnectionNode key={conn.id} conn={conn} />
          ))
        )}
      </Box>
    </Box>
  );
}
