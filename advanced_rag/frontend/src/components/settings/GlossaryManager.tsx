/**
 * GlossaryManager — per-database business-glossary editor (Settings module).
 *
 * The glossary is the DB agent's semantic layer: metric definitions ("revenue =
 * SUM(...)"), canonical join paths, and value synonyms. Injecting it into SQL
 * generation is the single biggest accuracy lever — so "top customers by revenue"
 * always compiles to the same correct SQL. This UI lets a user view / add / edit /
 * delete terms and auto-draft them from the schema.
 */
import { useMemo, useState } from 'react';
import {
  Box, Card, CardContent, Typography, Button, IconButton, TextField, MenuItem,
  Chip, Tooltip, CircularProgress, alpha,
} from '@mui/material';
import {
  AutoAwesomeRounded, AddRounded, DeleteOutlineRounded, EditRounded,
  CheckRounded, CloseRounded, MenuBookRounded,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { databaseApi } from '@/api/database';
import { useSectionStyles } from './sectionStyles';

export default function GlossaryManager() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();

  const [connId, setConnId] = useState<string>('');
  const [adding, setAdding] = useState(false);
  const [newTerm, setNewTerm] = useState('');
  const [newDef, setNewDef] = useState('');
  const [editKey, setEditKey] = useState<string | null>(null);
  const [editDef, setEditDef] = useState('');

  const { data: conns } = useQuery({
    queryKey: ['db', 'connections'],
    queryFn: databaseApi.listConnections,
  });

  // Default to the first connection once the list loads.
  const connections = conns?.connections ?? [];
  const activeConn = connId || connections[0]?.id || '';

  const { data: glossary, isLoading: glossaryLoading } = useQuery({
    queryKey: ['db', 'glossary', activeConn],
    queryFn: () => databaseApi.getGlossary(activeConn),
    enabled: !!activeConn,
  });

  const terms = useMemo(
    () => Object.entries(glossary?.terms ?? {}).sort((a, b) => a[0].localeCompare(b[0])),
    [glossary],
  );

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ['db', 'glossary', activeConn] });

  const upsert = useMutation({
    mutationFn: ({ term, definition }: { term: string; definition: string }) =>
      databaseApi.upsertGlossaryTerm(activeConn, term, definition),
    onSuccess: () => { invalidate(); },
    onError: (e: Error) => enqueueSnackbar(`Save failed: ${e.message}`, { variant: 'error' }),
  });

  const remove = useMutation({
    mutationFn: (term: string) => databaseApi.deleteGlossaryTerm(activeConn, term),
    onSuccess: () => { invalidate(); enqueueSnackbar('Term removed', { variant: 'info' }); },
    onError: (e: Error) => enqueueSnackbar(`Delete failed: ${e.message}`, { variant: 'error' }),
  });

  const generate = useMutation({
    mutationFn: () => databaseApi.generateGlossary(activeConn),
    onSuccess: (r) => {
      invalidate();
      enqueueSnackbar(`Generated ${r.count} term${r.count === 1 ? '' : 's'} from the schema`,
        { variant: 'success' });
    },
    onError: (e: Error) => enqueueSnackbar(`Generate failed: ${e.message}`, { variant: 'error' }),
  });

  const saveNew = () => {
    const t = newTerm.trim();
    if (!t || !newDef.trim()) return;
    upsert.mutate({ term: t, definition: newDef.trim() }, {
      onSuccess: () => { setAdding(false); setNewTerm(''); setNewDef(''); },
    });
  };

  const monoSx = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.78rem' };

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <MenuBookRounded sx={{ fontSize: 18, color: theme.palette.primary.main }} />
          Business Glossary
          <Box sx={{ flexGrow: 1 }} />
          <Chip label="Semantic layer" size="small" variant="outlined"
            sx={{ fontSize: '0.65rem', height: 20, fontWeight: 700 }} />
        </Typography>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontSize: '0.8rem', lineHeight: 1.6 }}>
          Define metrics, canonical joins, and value synonyms per database. The agent injects
          these into SQL generation so the same question always compiles to the same correct query.
        </Typography>

        {connections.length === 0 ? (
          <Typography variant="body2" color="text.disabled" sx={{ fontSize: '0.82rem', py: 2 }}>
            No database connections yet. Add one from the Database page first.
          </Typography>
        ) : (
          <>
            {/* Connection picker + actions */}
            <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap', mb: 2 }}>
              <TextField
                select size="small" label="Database" value={activeConn}
                onChange={(e) => { setConnId(e.target.value); setEditKey(null); setAdding(false); }}
                sx={{ minWidth: 200 }}
              >
                {connections.map((c) => (
                  <MenuItem key={c.id} value={c.id} sx={{ fontSize: '0.82rem' }}>
                    {c.name} <Typography component="span" variant="caption" color="text.disabled" sx={{ ml: 0.75 }}>
                      {c.connector_type}
                    </Typography>
                  </MenuItem>
                ))}
              </TextField>
              <Box sx={{ flexGrow: 1 }} />
              <Button
                size="small" variant="outlined" startIcon={<AddRounded />}
                onClick={() => { setAdding(true); setEditKey(null); }}
                sx={{ borderRadius: '6px', fontSize: '0.75rem' }}
              >
                Add term
              </Button>
              <Button
                size="small" variant="contained" disableElevation
                startIcon={generate.isPending
                  ? <CircularProgress size={14} color="inherit" /> : <AutoAwesomeRounded />}
                onClick={() => generate.mutate()}
                disabled={generate.isPending}
                sx={{ borderRadius: '6px', fontSize: '0.75rem' }}
              >
                {generate.isPending ? 'Generating…' : 'Generate from schema'}
              </Button>
            </Box>

            {/* Add-term inline form */}
            {adding && (
              <Box sx={{
                display: 'flex', gap: 1, alignItems: 'flex-start', mb: 1.5, p: 1.5,
                borderRadius: '8px', bgcolor: alpha(theme.palette.primary.main, isDark ? 0.08 : 0.05),
                border: `1px dashed ${alpha(theme.palette.primary.main, 0.35)}`,
              }}>
                <TextField
                  size="small" label="Term" placeholder="total_sales" value={newTerm}
                  onChange={(e) => setNewTerm(e.target.value)} sx={{ width: 180 }}
                  inputProps={{ style: { fontSize: '0.8rem' } }}
                />
                <TextField
                  size="small" label="Definition" fullWidth multiline maxRows={4}
                  placeholder="SUM(Invoices.UnitPrice * Quantity * (1 - Discount))"
                  value={newDef} onChange={(e) => setNewDef(e.target.value)}
                  inputProps={{ style: { fontSize: '0.8rem' } }}
                />
                <Tooltip title="Save term">
                  <span>
                    <IconButton size="small" color="primary" onClick={saveNew}
                      disabled={!newTerm.trim() || !newDef.trim() || upsert.isPending}>
                      <CheckRounded fontSize="small" />
                    </IconButton>
                  </span>
                </Tooltip>
                <IconButton size="small" onClick={() => { setAdding(false); setNewTerm(''); setNewDef(''); }}>
                  <CloseRounded fontSize="small" />
                </IconButton>
              </Box>
            )}

            {/* Terms list */}
            {glossaryLoading ? (
              <Typography variant="caption" color="text.disabled">Loading glossary…</Typography>
            ) : terms.length === 0 ? (
              <Typography variant="body2" color="text.disabled" sx={{ fontSize: '0.82rem', py: 1.5 }}>
                No terms yet. Use <b>Generate from schema</b> for an AI-drafted starting point, then refine.
              </Typography>
            ) : (
              <Box sx={{ border: `1px solid ${theme.palette.divider}`, borderRadius: '8px', overflow: 'hidden' }}>
                {terms.map(([term, def], i) => (
                  <Box key={term} sx={{
                    display: 'flex', gap: 1.5, alignItems: 'flex-start', px: 1.75, py: 1.25,
                    borderTop: i === 0 ? 'none' : `1px solid ${theme.palette.divider}`,
                    '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.015)' },
                  }}>
                    <Typography sx={{ ...monoSx, fontWeight: 700, minWidth: 150, color: theme.palette.primary.main, wordBreak: 'break-word' }}>
                      {term}
                    </Typography>
                    {editKey === term ? (
                      <TextField
                        size="small" fullWidth multiline maxRows={5} value={editDef}
                        onChange={(e) => setEditDef(e.target.value)} autoFocus
                        inputProps={{ style: { fontSize: '0.8rem', fontFamily: 'ui-monospace, monospace' } }}
                      />
                    ) : (
                      <Typography sx={{ ...monoSx, flexGrow: 1, color: theme.palette.text.secondary, wordBreak: 'break-word', whiteSpace: 'pre-wrap' }}>
                        {def}
                      </Typography>
                    )}
                    <Box sx={{ display: 'flex', flexShrink: 0 }}>
                      {editKey === term ? (
                        <>
                          <Tooltip title="Save">
                            <IconButton size="small" color="primary"
                              onClick={() => upsert.mutate({ term, definition: editDef.trim() },
                                { onSuccess: () => setEditKey(null) })}>
                              <CheckRounded fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <IconButton size="small" onClick={() => setEditKey(null)}>
                            <CloseRounded fontSize="small" />
                          </IconButton>
                        </>
                      ) : (
                        <>
                          <Tooltip title="Edit definition">
                            <IconButton size="small" onClick={() => { setEditKey(term); setEditDef(def); setAdding(false); }}>
                              <EditRounded fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Delete term">
                            <IconButton size="small" color="error" onClick={() => remove.mutate(term)}>
                              <DeleteOutlineRounded fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        </>
                      )}
                    </Box>
                  </Box>
                ))}
              </Box>
            )}
            {terms.length > 0 && (
              <Typography variant="caption" color="text.disabled" sx={{ display: 'block', mt: 1, fontSize: '0.7rem' }}>
                {terms.length} term{terms.length === 1 ? '' : 's'} · to rename a term, delete it and add a new one.
              </Typography>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
