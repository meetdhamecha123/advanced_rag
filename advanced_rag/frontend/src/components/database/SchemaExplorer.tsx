/**
 * SchemaExplorer — Collapsible tree: Tables → Columns with type chips and row counts.
 * Uses DB-type-aware coloring for visual consistency.
 */

import { useState } from 'react';
import {
  Box, Typography, Collapse, List, ListItemButton,
  ListItemText, ListItemIcon, Tooltip, CircularProgress,
  Divider, alpha,
} from '@mui/material';
import {
  KeyboardArrowRight, KeyboardArrowDown, TableChart,
} from '@mui/icons-material';
import { useTheme } from '@mui/material/styles';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import type { TableSchema, ColumnSchema } from '@/api/database';

function typeColor(dtype: string): string {
  const d = dtype.toUpperCase();
  if (['INTEGER', 'BIGINT', 'INT', 'DOUBLE', 'FLOAT', 'DECIMAL', 'NUMERIC', 'SMALLINT', 'TINYINT'].some(t => d.includes(t))) return '#64B5F6';
  if (['VARCHAR', 'TEXT', 'CHAR', 'STRING', 'BLOB'].some(t => d.includes(t))) return '#81C784';
  if (['TIMESTAMP', 'DATE', 'TIME', 'DATETIME'].some(t => d.includes(t))) return '#FFB74D';
  if (['BOOLEAN', 'BOOL'].some(t => d.includes(t))) return '#F48FB1';
  return '#90A4AE';
}

function ColumnRow({ col }: { col: ColumnSchema }) {
  const color = typeColor(col.data_type);
  return (
    <Box
      sx={{
        display: 'flex', alignItems: 'center', gap: 0.75,
        px: 1.5, py: 0.3,
        '&:hover': { bgcolor: 'action.hover' },
        transition: 'background 0.1s',
      }}
    >
      {/* Column indicator */}
      <Box sx={{
        width: 4, height: 4, borderRadius: '50%',
        bgcolor: col.is_primary_key ? 'warning.main' : color,
        flexShrink: 0,
      }} />

      {/* Name */}
      <Tooltip title={col.is_primary_key ? 'Primary Key' : col.foreign_key ? `FK → ${col.foreign_key}` : ''} arrow>
        <Typography
          variant="caption"
          sx={{
            flex: 1, fontFamily: 'monospace', fontSize: 11,
            fontWeight: col.is_primary_key ? 700 : 400,
            color: col.is_primary_key ? 'warning.main' : 'text.secondary',
          }}
          noWrap
        >
          {col.name}
          {col.is_primary_key && ' 🔑'}
        </Typography>
      </Tooltip>

      {/* Type badge */}
      <Box sx={{
        px: 0.6, py: 0.1, borderRadius: 0.5,
        bgcolor: alpha(color, 0.12),
        flexShrink: 0,
      }}>
        <Typography variant="caption" sx={{ fontSize: 9, fontFamily: 'monospace', color, fontWeight: 600 }}>
          {col.data_type}
        </Typography>
      </Box>
    </Box>
  );
}

function TableNode({ table }: { table: TableSchema }) {
  const [open, setOpen] = useState(false);
  const { activeTable, setActiveTable } = useDatabaseStore();
  const isActive = activeTable === table.name;
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <>
      <ListItemButton
        onClick={() => { setOpen(!open); setActiveTable(table.name); }}
        selected={isActive}
        dense
        sx={{
          borderRadius: 1, mx: 0.5, py: 0.35, minHeight: 28,
          '&.Mui-selected': {
            bgcolor: alpha(theme.palette.primary.main, isDark ? 0.12 : 0.08),
            borderLeft: `2px solid ${theme.palette.primary.main}`,
          },
        }}
      >
        <ListItemIcon sx={{ minWidth: 22 }}>
          {open
            ? <KeyboardArrowDown sx={{ fontSize: 14, color: 'text.disabled' }} />
            : <KeyboardArrowRight sx={{ fontSize: 14, color: 'text.disabled' }} />
          }
        </ListItemIcon>

        <TableChart sx={{ fontSize: 16, mr: 1, color: 'text.secondary' }} />

        <ListItemText
          primary={
            <Typography
              variant="body2"
              fontWeight={isActive ? 600 : 400}
              fontFamily="monospace"
              noWrap
              sx={{ fontSize: 11 }}
            >
              {table.name}
            </Typography>
          }
        />

        {table.row_count !== undefined && (
          <Typography variant="caption" sx={{ fontSize: 9, color: 'text.disabled', fontFamily: 'monospace' }}>
            {table.row_count.toLocaleString()}
          </Typography>
        )}
      </ListItemButton>

      <Collapse in={open} unmountOnExit>
        <Box sx={{
          ml: 3.5, borderLeft: `1px solid ${alpha(theme.palette.divider, 0.5)}`,
          mb: 0.5,
        }}>
          {table.columns.map((col) => (
            <ColumnRow key={col.name} col={col} />
          ))}
        </Box>
      </Collapse>
    </>
  );
}

export default function SchemaExplorer() {
  const { activeConnectionId, schemas } = useDatabaseStore();
  const schema = activeConnectionId ? schemas[activeConnectionId] : null;

  if (!activeConnectionId) {
    return (
      <Box sx={{ p: 2, textAlign: 'center' }}>
        <TableChart sx={{ fontSize: 32, mb: 1, color: 'text.disabled' }} />
        <Typography variant="caption" color="text.secondary">
          Select a connection to explore
        </Typography>
      </Box>
    );
  }

  if (!schema) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', pt: 3 }}>
        <CircularProgress size={20} />
      </Box>
    );
  }

  return (
    <Box sx={{ flex: 1, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
      <Box sx={{ px: 1.5, py: 0.5 }}>
        <Typography variant="caption" color="text.disabled" fontFamily="monospace" sx={{ fontSize: 10 }}>
          {schema.connector_type?.toUpperCase()} · {schema.tables.length} table{schema.tables.length !== 1 ? 's' : ''}
        </Typography>
      </Box>
      <Divider />
      <List dense disablePadding sx={{ flex: 1, overflowY: 'auto', py: 0.25 }}>
        {schema.tables.map((table) => (
          <TableNode key={table.name} table={table} />
        ))}
      </List>
    </Box>
  );
}
