/**
 * DocumentSelector — checkbox-based multi-document selector for chat.
 *
 * Features:
 *   - Search/filter documents by name
 *   - Select/deselect individual documents via checkboxes
 *   - Select All / Deselect All toggle
 *   - Only "indexed" documents are shown and selectable
 *   - Compact chip display when collapsed
 */

import { useState, useMemo } from 'react';
import {
  Box,
  Typography,
  Checkbox,
  FormControlLabel,
  TextField,
  InputAdornment,
  IconButton,
  Chip,
  Collapse,
  Tooltip,
  Divider,
  alpha,
  Badge,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Search,
  ExpandMore,
  ExpandLess,
  SelectAll,
  Deselect,
  Description,
  CheckCircle,
} from '@mui/icons-material';
import type { DocumentMetadata } from '@/types/document';

interface DocumentSelectorProps {
  /** All indexed documents available for selection */
  documents: DocumentMetadata[];
  /** Currently selected document IDs */
  selectedIds: string[];
  /** Callback when selection changes */
  onSelectionChange: (ids: string[]) => void;
  /** Disable interaction (e.g. while sending) */
  disabled?: boolean;
}

export default function DocumentSelector({
  documents,
  selectedIds,
  onSelectionChange,
  disabled = false,
}: DocumentSelectorProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [expanded, setExpanded] = useState(false);
  const [search, setSearch] = useState('');

  // Filter documents by search term
  const filtered = useMemo(() => {
    if (!search.trim()) return documents;
    const q = search.toLowerCase();
    return documents.filter(
      (d) =>
        d.name.toLowerCase().includes(q) ||
        d.original_filename.toLowerCase().includes(q),
    );
  }, [documents, search]);

  const allSelected = documents.length > 0 && selectedIds.length === documents.length;
  const noneSelected = selectedIds.length === 0;

  const handleToggle = (docId: string) => {
    if (selectedIds.includes(docId)) {
      onSelectionChange(selectedIds.filter((id) => id !== docId));
    } else {
      onSelectionChange([...selectedIds, docId]);
    }
  };

  const handleSelectAll = () => {
    if (allSelected) {
      onSelectionChange([]);
    } else {
      onSelectionChange(documents.map((d) => d.id));
    }
  };

  if (documents.length === 0) return null;

  return (
    <Box
      sx={{
        borderRadius: 2,
        border: `1px solid ${alpha(theme.palette.divider, 0.6)}`,
        bgcolor: isDark
          ? alpha('#fff', 0.02)
          : alpha(theme.palette.primary.main, 0.02),
        overflow: 'hidden',
        transition: 'all 0.25s ease',
        opacity: disabled ? 0.6 : 1,
        pointerEvents: disabled ? 'none' : 'auto',
      }}
    >
      {/* ── Header (always visible) ─────────────────────────────────── */}
      <Box
        onClick={() => setExpanded(!expanded)}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 1.5,
          py: 1,
          cursor: 'pointer',
          '&:hover': {
            bgcolor: alpha(theme.palette.primary.main, 0.04),
          },
          transition: 'background 0.15s',
        }}
      >
        <Description sx={{ fontSize: 18, color: theme.palette.primary.main }} />
        <Typography
          variant="body2"
          sx={{ fontWeight: 600, flex: 1, fontSize: '0.8rem' }}
        >
          Document Scope
        </Typography>
        <Badge
          badgeContent={selectedIds.length}
          color="primary"
          max={99}
          sx={{
            '& .MuiBadge-badge': {
              fontSize: '0.65rem',
              height: 18,
              minWidth: 18,
            },
          }}
        >
          <Chip
            label={
              noneSelected
                ? 'All docs'
                : selectedIds.length === 1
                  ? '1 doc'
                  : `${selectedIds.length} docs`
            }
            size="small"
            color={noneSelected ? 'default' : 'primary'}
            variant={noneSelected ? 'outlined' : 'filled'}
            sx={{
              height: 22,
              fontSize: '0.7rem',
              fontWeight: 700,
            }}
          />
        </Badge>
        <IconButton size="small" sx={{ p: 0.25 }}>
          {expanded ? (
            <ExpandLess sx={{ fontSize: 18 }} />
          ) : (
            <ExpandMore sx={{ fontSize: 18 }} />
          )}
        </IconButton>
      </Box>

      {/* ── Expanded selector panel ────────────────────────────────── */}
      <Collapse in={expanded}>
        <Divider />
        <Box sx={{ px: 1.5, pt: 1, pb: 0.5 }}>
          {/* Search + Select All */}
          <Box sx={{ display: 'flex', gap: 1, mb: 1, alignItems: 'center' }}>
            <TextField
              size="small"
              placeholder="Search documents…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              sx={{
                flex: 1,
                '& .MuiOutlinedInput-root': {
                  height: 32,
                  fontSize: '0.8rem',
                },
              }}
              slotProps={{
                input: {
                  startAdornment: (
                    <InputAdornment position="start">
                      <Search sx={{ fontSize: 16, color: theme.palette.text.secondary }} />
                    </InputAdornment>
                  ),
                },
              }}
            />
            <Tooltip title={allSelected ? 'Deselect All' : 'Select All'}>
              <IconButton
                size="small"
                onClick={handleSelectAll}
                sx={{
                  bgcolor: alpha(theme.palette.primary.main, 0.08),
                  '&:hover': {
                    bgcolor: alpha(theme.palette.primary.main, 0.16),
                  },
                }}
              >
                {allSelected ? (
                  <Deselect sx={{ fontSize: 16 }} />
                ) : (
                  <SelectAll sx={{ fontSize: 16 }} />
                )}
              </IconButton>
            </Tooltip>
          </Box>

          {/* Document checkboxes */}
          <Box
            sx={{
              maxHeight: 200,
              overflowY: 'auto',
              '&::-webkit-scrollbar': { width: 4 },
              '&::-webkit-scrollbar-thumb': {
                bgcolor: alpha(theme.palette.text.primary, 0.15),
                borderRadius: 2,
              },
            }}
          >
            {filtered.map((doc) => {
              const isSelected = selectedIds.includes(doc.id);
              return (
                <Box
                  key={doc.id}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    borderRadius: 1,
                    px: 0.5,
                    py: 0.25,
                    mb: 0.25,
                    bgcolor: isSelected
                      ? alpha(theme.palette.primary.main, 0.06)
                      : 'transparent',
                    '&:hover': {
                      bgcolor: alpha(theme.palette.primary.main, 0.08),
                    },
                    transition: 'background 0.12s',
                    cursor: 'pointer',
                  }}
                  onClick={() => handleToggle(doc.id)}
                >
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={isSelected}
                        onChange={() => handleToggle(doc.id)}
                        size="small"
                        sx={{
                          p: 0.5,
                          '& .MuiSvgIcon-root': { fontSize: 16 },
                        }}
                      />
                    }
                    label={
                      <Box
                        sx={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 0.5,
                          overflow: 'hidden',
                        }}
                      >
                        <Typography
                          variant="body2"
                          noWrap
                          sx={{
                            fontSize: '0.78rem',
                            fontWeight: isSelected ? 600 : 400,
                            maxWidth: 180,
                          }}
                        >
                          {doc.name}
                        </Typography>
                        {doc.status === 'indexed' && (
                          <CheckCircle
                            sx={{
                              fontSize: 12,
                              color: theme.palette.success.main,
                              flexShrink: 0,
                            }}
                          />
                        )}
                      </Box>
                    }
                    sx={{
                      m: 0,
                      width: '100%',
                      '& .MuiFormControlLabel-label': { flex: 1 },
                    }}
                  />
                </Box>
              );
            })}

            {filtered.length === 0 && (
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ py: 2, textAlign: 'center', fontSize: '0.78rem' }}
              >
                No documents match "{search}"
              </Typography>
            )}
          </Box>

          {/* Selection summary */}
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ display: 'block', mt: 0.5, mb: 0.5, textAlign: 'center' }}
          >
            {noneSelected
              ? 'No filter — searching all documents'
              : `Searching ${selectedIds.length} of ${documents.length} documents`}
          </Typography>
        </Box>
      </Collapse>
    </Box>
  );
}
