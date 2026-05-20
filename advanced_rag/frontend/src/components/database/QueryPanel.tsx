/**
 * QueryPanel — Premium SQL editor with syntax-aware textarea + inline result table.
 * Features: Ctrl+Enter run, auto-populate from active table, CSV copy, execution stats.
 */

import { useRef, useEffect } from 'react';
import {
  Box, Button, Typography, Alert,
  Chip, CircularProgress, Tooltip,
  IconButton, alpha,
} from '@mui/material';
import {
  PlayArrow, ContentCopy, Clear, BoltRounded, Timer,
} from '@mui/icons-material';
import { useTheme } from '@mui/material/styles';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import { databaseApi } from '@/api/database';
import { useSnackbar } from 'notistack';

export default function QueryPanel() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const textRef = useRef<HTMLTextAreaElement>(null);

  const {
    activeConnectionId, activeTable, schemas,
    queryText, setQueryText,
    queryResult, setQueryResult,
    queryLoading, setQueryLoading,
    queryError, setQueryError,
  } = useDatabaseStore();

  const schema = activeConnectionId ? schemas[activeConnectionId] : null;

  // Auto-populate query when table is selected
  useEffect(() => {
    if (activeTable && activeConnectionId) {
      const alias = schema?.connector_type === 'sqlite' ? 'user_sqlite' : 'data';
      const tbl = schema?.connector_type === 'sqlite' ? `${alias}.${activeTable}` : activeTable;
      setQueryText(`SELECT *\nFROM ${tbl}\nLIMIT 100`);
    }
  }, [activeTable, activeConnectionId, schema?.connector_type, setQueryText]);

  const handleRun = async () => {
    if (!activeConnectionId || !queryText.trim()) return;
    setQueryLoading(true);
    setQueryError(null);
    setQueryResult(null);
    try {
      const result = await databaseApi.executeQuery({
        connection_id: activeConnectionId,
        query: queryText, page: 1, page_size: 200,
      });
      setQueryResult(result);
    } catch (e: unknown) {
      setQueryError((e as Error).message);
    } finally { setQueryLoading(false); }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); handleRun(); }
  };

  const handleCopy = () => {
    if (queryResult) {
      const csv = [queryResult.columns.join(','), ...queryResult.rows.map((r) => r.join(','))].join('\n');
      navigator.clipboard.writeText(csv);
      enqueueSnackbar('Copied as CSV', { variant: 'success' });
    }
  };

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      {/* ── Header ───────────────────────────────────────────────────── */}
      <Box sx={{
        px: 1.5, py: 0.75, display: 'flex', alignItems: 'center', gap: 0.75,
        borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
        flexShrink: 0,
      }}>
        <BoltRounded sx={{ fontSize: 14, color: 'warning.main' }} />
        <Typography variant="caption" fontWeight={700} sx={{ flex: 1, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5 }}>
          SQL Query
        </Typography>
        <Typography variant="caption" color="text.disabled" sx={{ fontSize: 9 }}>
          Ctrl+Enter to run
        </Typography>
      </Box>

      {/* ── SQL Editor ───────────────────────────────────────────────── */}
      <Box sx={{ px: 1.5, pt: 1, pb: 0.75, flexShrink: 0 }}>
        <Box
          component="textarea"
          ref={textRef}
          value={queryText}
          onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setQueryText(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={6}
          spellCheck={false}
          placeholder="SELECT * FROM user_sqlite.documents LIMIT 100"
          sx={{
            width: '100%', boxSizing: 'border-box',
            p: 1.5,
            fontFamily: '"JetBrains Mono", "Fira Code", "Consolas", monospace',
            fontSize: 12, lineHeight: 1.6, letterSpacing: 0.2,
            resize: 'vertical', minHeight: 100, maxHeight: 220,
            bgcolor: isDark ? '#0A0E1A' : '#F0F2F7',
            border: `1px solid ${isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)'}`,
            borderRadius: '8px',
            color: isDark ? '#E0E6F0' : '#1A1A2E',
            outline: 'none',
            transition: 'border-color 0.15s, box-shadow 0.15s',
            '&:focus': {
              borderColor: theme.palette.primary.main,
              boxShadow: `0 0 0 3px ${alpha(theme.palette.primary.main, 0.15)}`,
            },
            '&::placeholder': { color: alpha(theme.palette.text.disabled, 0.5) },
          }}
        />

        {/* Action bar */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mt: 0.75 }}>
          <Button
            variant="contained"
            size="small"
            startIcon={queryLoading ? <CircularProgress size={12} color="inherit" /> : <PlayArrow sx={{ fontSize: 14 }} />}
            onClick={handleRun}
            disabled={queryLoading || !activeConnectionId || !queryText.trim()}
            sx={{
              textTransform: 'none', fontWeight: 600, fontSize: 11,
              px: 2, py: 0.5, borderRadius: 1.5, minWidth: 70,
              background: `linear-gradient(135deg, ${theme.palette.primary.main}, ${theme.palette.secondary.main})`,
              boxShadow: `0 2px 8px ${alpha(theme.palette.primary.main, 0.3)}`,
            }}
          >
            {queryLoading ? 'Running…' : 'Run'}
          </Button>
          <Tooltip title="Clear" arrow>
            <IconButton size="small" onClick={() => { setQueryText(''); setQueryResult(null); setQueryError(null); }} sx={{ p: 0.4 }}>
              <Clear sx={{ fontSize: 14 }} />
            </IconButton>
          </Tooltip>
          {queryResult && (
            <Tooltip title="Copy as CSV" arrow>
              <IconButton size="small" onClick={handleCopy} sx={{ p: 0.4 }}>
                <ContentCopy sx={{ fontSize: 14 }} />
              </IconButton>
            </Tooltip>
          )}

          {/* Stats */}
          {queryResult && (
            <Box sx={{ ml: 'auto', display: 'flex', gap: 0.5 }}>
              <Chip
                label={`${queryResult.row_count} rows`}
                size="small"
                sx={{
                  height: 20, fontSize: 10, fontWeight: 600,
                  bgcolor: alpha(theme.palette.primary.main, 0.1),
                  color: 'primary.main',
                  border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`,
                }}
              />
              <Chip
                icon={<Timer sx={{ fontSize: 10 }} />}
                label={`${queryResult.execution_time_ms.toFixed(1)}ms`}
                size="small"
                sx={{
                  height: 20, fontSize: 10, fontWeight: 600,
                  bgcolor: alpha('#4CAF50', 0.1),
                  color: '#4CAF50',
                  border: `1px solid ${alpha('#4CAF50', 0.2)}`,
                  '& .MuiChip-icon': { color: '#4CAF50', ml: 0.3 },
                }}
              />
            </Box>
          )}
        </Box>
      </Box>

      {/* ── Results ──────────────────────────────────────────────────── */}
      <Box sx={{
        flex: 1, overflow: 'hidden', display: 'flex', flexDirection: 'column',
        minHeight: 0, borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}`,
      }}>
        {queryError && (
          <Alert
            severity="error"
            variant="outlined"
            sx={{
              m: 1, py: 0.25, borderRadius: 1.5,
              '& .MuiAlert-message': { fontSize: 11, fontFamily: 'monospace' },
            }}
          >
            {queryError}
          </Alert>
        )}

        {!queryResult && !queryError && !queryLoading && (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 1, flexDirection: 'column', gap: 1 }}>
            <Box sx={{
              width: 48, height: 48, borderRadius: '12px',
              bgcolor: alpha(theme.palette.primary.main, 0.08),
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>
              <BoltRounded sx={{ fontSize: 22, color: alpha(theme.palette.primary.main, 0.4) }} />
            </Box>
            <Typography variant="caption" color="text.disabled" sx={{ fontSize: 11 }}>
              {activeConnectionId ? 'Write SQL and hit Run' : 'Connect first'}
            </Typography>
          </Box>
        )}

        {queryLoading && (
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 1, gap: 1 }}>
            <CircularProgress size={18} />
            <Typography variant="caption" color="text.secondary" sx={{ fontSize: 11 }}>Executing query…</Typography>
          </Box>
        )}

        {queryResult && !queryLoading && (
          <Box sx={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
            <Box
              component="table"
              sx={{
                width: '100%', borderCollapse: 'separate', borderSpacing: 0,
                fontFamily: '"JetBrains Mono", "Fira Code", monospace', fontSize: 11,
              }}
            >
              <thead>
                <tr>
                  {queryResult.columns.map((col) => (
                    <Box
                      key={col}
                      component="th"
                      sx={{
                        px: 1, py: 0.5, textAlign: 'left', whiteSpace: 'nowrap',
                        position: 'sticky', top: 0, zIndex: 1,
                        bgcolor: isDark ? '#0F1528' : '#EEF1F6',
                        borderBottom: `2px solid ${alpha(theme.palette.primary.main, 0.3)}`,
                        fontSize: 10, fontWeight: 700, color: 'primary.main',
                      }}
                    >
                      {col}
                    </Box>
                  ))}
                </tr>
              </thead>
              <tbody>
                {queryResult.rows.map((row, i) => (
                  <Box
                    key={i}
                    component="tr"
                    sx={{
                      '&:hover td': { bgcolor: alpha(theme.palette.primary.main, 0.04) },
                      '&:nth-of-type(even) td': { bgcolor: alpha(isDark ? '#fff' : '#000', 0.015) },
                    }}
                  >
                    {row.map((cell, j) => (
                      <Box
                        key={j}
                        component="td"
                        sx={{
                          px: 1, py: 0.35,
                          borderBottom: `1px solid ${alpha(theme.palette.divider, 0.2)}`,
                          maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                          color: cell === null ? 'text.disabled' : 'text.primary',
                          fontStyle: cell === null ? 'italic' : 'normal',
                        }}
                        title={cell !== null ? String(cell) : 'NULL'}
                      >
                        {cell === null ? (
                          <Box component="span" sx={{ px: 0.4, py: 0.1, borderRadius: 0.5, fontSize: 9,
                            bgcolor: alpha(theme.palette.warning.main, 0.1), color: alpha(theme.palette.warning.main, 0.5) }}>
                            NULL
                          </Box>
                        ) : String(cell)}
                      </Box>
                    ))}
                  </Box>
                ))}
              </tbody>
            </Box>
          </Box>
        )}
      </Box>
    </Box>
  );
}
