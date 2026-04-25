/**
 * Viewer — VS Code–style split layout.
 *
 *  ┌──────────────────┬────────────────────────────────────────┐
 *  │  File Explorer   │           Document Preview             │
 *  │  (left panel)    │           (right pane)                 │
 *  │                  │                                        │
 *  │  [📄] Report.pdf │  <iframe src="/view/…" />             │
 *  │  [📄] Notes.txt  │   or extracted-text fallback           │
 *  │  …               │                                        │
 *  └──────────────────┴────────────────────────────────────────┘
 *
 * No checkboxes — just click a document name to open it.
 * Close button (×) on the preview pane closes the current file.
 */

import { useState, useRef, useCallback } from 'react';
import {
  Box,
  Typography,
  IconButton,
  Tooltip,
  Chip,
  LinearProgress,
  CircularProgress,
  alpha,
  InputBase,
} from '@mui/material';
import {
  Search,
  Close as CloseIcon,
  Download,
  OpenInNew,
  FolderOff,
  Article,
  InsertDriveFileOutlined,
  RefreshOutlined,
  FolderOutlined,
} from '@mui/icons-material';
import { useTheme } from '@mui/material/styles';
import { useQuery } from '@tanstack/react-query';
import { documentsApi } from '@/api/documents';
import { getMimeInfo } from '@/utils/mimeIcons';
import { formatFileSize } from '@/utils/formatters';
import type { DocumentMetadata } from '@/types/document';

// ── MIME types the browser can render inline ─────────────────────────────────
const INLINE_MIME = new Set([
  'application/pdf',
  'text/plain',
  'text/csv',
  'text/html',
  'image/png',
  'image/jpeg',
  'image/jpg',
  'image/gif',
  'image/webp',
  'image/tiff',
  'image/bmp',
]);

// ── Status badge colors ─────────────────────────────────────────────────────
const STATUS_COLOR: Record<string, string> = {
  indexed:    '#10B981',
  processing: '#3B82F6',
  pending:    '#F59E0B',
  failed:     '#EF4444',
};

// ── Left panel: single file row ──────────────────────────────────────────────
function FileRow({
  doc,
  isActive,
  onClick,
}: {
  doc: DocumentMetadata;
  isActive: boolean;
  onClick: () => void;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const mime   = getMimeInfo(doc.mime_type);
  const Icon   = mime.icon;

  return (
    <Box
      onClick={onClick}
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        px: 1.5,
        py: 0.6,
        cursor: 'pointer',
        borderLeft: isActive
          ? `2px solid ${theme.palette.primary.main}`
          : '2px solid transparent',
        bgcolor: isActive
          ? alpha(theme.palette.primary.main, isDark ? 0.12 : 0.07)
          : 'transparent',
        transition: 'background 0.12s, border-color 0.12s',
        '&:hover': {
          bgcolor: isActive
            ? alpha(theme.palette.primary.main, isDark ? 0.16 : 0.1)
            : isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
        },
      }}
    >
      <Icon sx={{ fontSize: 14, color: mime.color, flexShrink: 0 }} />
      <Typography
        sx={{
          fontSize: '0.78rem',
          fontWeight: isActive ? 600 : 400,
          color: isActive
            ? isDark ? '#F1F5F9' : '#0F172A'
            : theme.palette.text.secondary,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          flex: 1,
          minWidth: 0,
        }}
      >
        {doc.name}
      </Typography>

      {/* Status dot */}
      <Box
        sx={{
          width: 6,
          height: 6,
          borderRadius: '50%',
          bgcolor: STATUS_COLOR[doc.status] ?? '#94A3B8',
          flexShrink: 0,
        }}
      />
    </Box>
  );
}

// ── Text preview fallback (DOCX, XLSX, etc.) ─────────────────────────────────
function TextPreview({ docId }: { docId: string }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { data, isLoading } = useQuery({
    queryKey: ['document', docId, 'preview'],
    queryFn: () => documentsApi.preview(docId),
    staleTime: 5 * 60_000,
  });

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', pt: 10 }}>
        <CircularProgress size={28} thickness={3} />
      </Box>
    );
  }

  const pages = data?.pages ?? [];

  if (!pages.length) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', pt: 12, gap: 1.5 }}>
        <FolderOff sx={{ fontSize: 44, color: 'text.disabled' }} />
        <Typography sx={{ fontSize: '0.85rem', color: 'text.disabled', fontStyle: 'italic' }}>
          No extracted text available.
        </Typography>
      </Box>
    );
  }

  const divider = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.08)';

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3, pb: 6 }}>
      {pages.map((p, i) => (
        <Box key={i}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
            <Box sx={{ height: 1, flex: 1, bgcolor: divider }} />
            <Typography sx={{
              fontSize: '0.6rem', fontWeight: 700, color: 'text.disabled',
              textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap',
            }}>
              Page {p.page_number}{p.word_count ? ` · ${p.word_count} words` : ''}
            </Typography>
            <Box sx={{ height: 1, flex: 1, bgcolor: divider }} />
          </Box>
          <Box sx={{
            p: 2.5, borderRadius: '6px',
            border: `1px solid ${divider}`,
            bgcolor: isDark ? alpha('#000', 0.18) : alpha('#3B82F6', 0.015),
            fontFamily: '"Inter", monospace',
            fontSize: '0.84rem', lineHeight: 1.9,
            color: isDark ? '#CBD5E1' : '#334155',
            whiteSpace: 'pre-wrap', wordBreak: 'break-word',
          }}>
            {p.content}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

// ── Main Viewer Page ──────────────────────────────────────────────────────────
const LEFT_PANEL_DEFAULT = 260;
const LEFT_PANEL_MIN     = 180;
const LEFT_PANEL_MAX     = 420;

export default function Viewer() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const [activeDoc, setActiveDoc] = useState<DocumentMetadata | null>(null);
  const [search,    setSearch]    = useState('');
  const [leftW,     setLeftW]     = useState(LEFT_PANEL_DEFAULT);
  const [iframeKey, setIframeKey] = useState(0); // force reload

  // drag-to-resize left panel
  const dragRef = useRef<{ startX: number; startW: number } | null>(null);
  const onDividerDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    dragRef.current = { startX: e.clientX, startW: leftW };
    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current) return;
      const next = Math.min(LEFT_PANEL_MAX, Math.max(LEFT_PANEL_MIN, dragRef.current.startW + ev.clientX - dragRef.current.startX));
      setLeftW(next);
    };
    const onUp = () => {
      dragRef.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, [leftW]);

  // fetch ALL documents (all statuses) for the file list
  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['documents', 'viewer-list'],
    queryFn: () => documentsApi.list(1, 100),
    staleTime: 30_000,
  });

  const allDocs = data?.documents ?? [];
  const filtered = search.trim()
    ? allDocs.filter((d) => d.name.toLowerCase().includes(search.toLowerCase()) || d.original_filename.toLowerCase().includes(search.toLowerCase()))
    : allDocs;

  // Split by status
  const indexed    = filtered.filter((d) => d.status === 'indexed');
  const others     = filtered.filter((d) => d.status !== 'indexed');

  const canInline  = activeDoc ? INLINE_MIME.has(activeDoc.mime_type) : false;
  const mime       = activeDoc ? getMimeInfo(activeDoc.mime_type) : null;
  const MimeIcon   = mime?.icon ?? Article;

  const bgPanel    = isDark ? '#060B14' : '#F1F5F9';
  const bgMain     = isDark ? '#0D1117' : '#FFFFFF';
  const border     = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)';

  return (
    <Box
      sx={{
        display: 'flex',
        flex: 1,                  // fills the flex column from AppShell
        minHeight: 0,             // allows flex child to shrink below content height
        borderRadius: '10px',
        overflow: 'hidden',
        border: `1px solid ${border}`,
        bgcolor: bgMain,
      }}
    >
      {/* ══ LEFT PANEL — File Explorer ══════════════════════════════════════ */}
      <Box
        sx={{
          width: leftW,
          minWidth: leftW,
          display: 'flex',
          flexDirection: 'column',
          bgcolor: bgPanel,
          borderRight: `1px solid ${border}`,
          overflow: 'hidden',
          flexShrink: 0,
        }}
      >
        {/* Explorer header */}
        <Box sx={{
          px: 1.5, py: 1,
          borderBottom: `1px solid ${border}`,
          display: 'flex', alignItems: 'center', gap: 1,
        }}>
          <FolderOutlined sx={{ fontSize: 13, color: 'text.disabled' }} />
          <Typography sx={{
            fontSize: '0.65rem', fontWeight: 700, letterSpacing: '0.07em',
            textTransform: 'uppercase', color: 'text.disabled', flex: 1,
          }}>
            Explorer
          </Typography>
          <Tooltip title="Refresh">
            <IconButton
              size="small"
              onClick={() => refetch()}
              sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'text.primary' } }}
            >
              <RefreshOutlined sx={{ fontSize: 13, animation: isFetching ? 'spin 1s linear infinite' : 'none',
                '@keyframes spin': { from: { transform: 'rotate(0deg)' }, to: { transform: 'rotate(360deg)' } } }} />
            </IconButton>
          </Tooltip>
        </Box>

        {/* Search bar */}
        <Box sx={{ px: 1, py: 0.75, borderBottom: `1px solid ${border}` }}>
          <Box sx={{
            display: 'flex', alignItems: 'center', gap: 0.75,
            px: 1, py: 0.4,
            borderRadius: '5px',
            bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)',
            border: `1px solid ${border}`,
          }}>
            <Search sx={{ fontSize: 13, color: 'text.disabled' }} />
            <InputBase
              placeholder="Filter files…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              sx={{ fontSize: '0.75rem', flex: 1, color: 'text.primary' }}
            />
            {search && (
              <IconButton size="small" onClick={() => setSearch('')} sx={{ p: 0, color: 'text.disabled' }}>
                <CloseIcon sx={{ fontSize: 11 }} />
              </IconButton>
            )}
          </Box>
        </Box>

        {/* File list */}
        <Box sx={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', pb: 2,
          '&::-webkit-scrollbar': { width: 4 },
          '&::-webkit-scrollbar-thumb': { bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.15)', borderRadius: 2 },
        }}>
          {isLoading ? (
            <LinearProgress sx={{ mt: 1 }} />
          ) : allDocs.length === 0 ? (
            <Box sx={{ px: 2, py: 3, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1 }}>
              <FolderOff sx={{ fontSize: 28, color: 'text.disabled' }} />
              <Typography sx={{ fontSize: '0.72rem', color: 'text.disabled', textAlign: 'center' }}>
                No documents uploaded yet.
              </Typography>
            </Box>
          ) : (
            <>
              {/* Indexed (readable) */}
              {indexed.length > 0 && (
                <>
                  <Box sx={{ px: 1.5, pt: 1.5, pb: 0.4 }}>
                    <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color: '#10B981', textTransform: 'uppercase', letterSpacing: '0.07em' }}>
                      Ready · {indexed.length}
                    </Typography>
                  </Box>
                  {indexed.map((doc) => (
                    <FileRow
                      key={doc.id}
                      doc={doc}
                      isActive={activeDoc?.id === doc.id}
                      onClick={() => setActiveDoc(doc)}
                    />
                  ))}
                </>
              )}

              {/* Other statuses */}
              {others.length > 0 && (
                <>
                  <Box sx={{ px: 1.5, pt: 1.5, pb: 0.4 }}>
                    <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color: 'text.disabled', textTransform: 'uppercase', letterSpacing: '0.07em' }}>
                      Other · {others.length}
                    </Typography>
                  </Box>
                  {others.map((doc) => (
                    <Tooltip
                      key={doc.id}
                      title={`Status: ${doc.status} — not yet readable`}
                      placement="right"
                      enterDelay={400}
                    >
                      <Box
                        sx={{
                          display: 'flex', alignItems: 'center', gap: 1,
                          px: 1.5, py: 0.6, opacity: 0.45,
                          cursor: 'not-allowed',
                          borderLeft: '2px solid transparent',
                        }}
                      >
                        <InsertDriveFileOutlined sx={{ fontSize: 13, color: STATUS_COLOR[doc.status] ?? '#94A3B8', flexShrink: 0 }} />
                        <Typography sx={{ fontSize: '0.77rem', color: 'text.disabled', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                          {doc.name}
                        </Typography>
                        <Chip
                          label={doc.status}
                          size="small"
                          sx={{ height: 14, fontSize: '0.55rem', bgcolor: alpha(STATUS_COLOR[doc.status] ?? '#94A3B8', 0.12), color: STATUS_COLOR[doc.status], '& .MuiChip-label': { px: 0.75 } }}
                        />
                      </Box>
                    </Tooltip>
                  ))}
                </>
              )}

              {filtered.length === 0 && search && (
                <Box sx={{ px: 2, py: 2 }}>
                  <Typography sx={{ fontSize: '0.75rem', color: 'text.disabled', fontStyle: 'italic' }}>
                    No matches for "{search}"
                  </Typography>
                </Box>
              )}
            </>
          )}
        </Box>

        {/* Footer: total count */}
        <Box sx={{ px: 1.5, py: 0.75, borderTop: `1px solid ${border}` }}>
          <Typography sx={{ fontSize: '0.62rem', color: 'text.disabled' }}>
            {allDocs.length} document{allDocs.length !== 1 ? 's' : ''} · {indexed.length} indexed
          </Typography>
        </Box>
      </Box>

      {/* ── Drag divider ────────────────────────────────────────────────────── */}
      <Box
        onMouseDown={onDividerDown}
        sx={{
          width: 4,
          flexShrink: 0,
          cursor: 'col-resize',
          bgcolor: 'transparent',
          transition: 'background-color 0.15s',
          '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.35) },
          zIndex: 1,
        }}
      />

      {/* ══ RIGHT PANE — Document Preview ═══════════════════════════════════ */}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0, bgcolor: bgMain }}>

        {activeDoc ? (
          <>
            {/* ── Preview top bar ── */}
            <Box sx={{
              display: 'flex', alignItems: 'center', gap: 1.5,
              px: 2, py: 0.85,
              borderBottom: `1px solid ${border}`,
              bgcolor: isDark ? '#060B14' : '#F8F9FB',
              flexShrink: 0,
            }}>
              {/* File icon */}
              <MimeIcon sx={{ fontSize: 16, color: mime?.color, flexShrink: 0 }} />

              {/* File name */}
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography sx={{
                  fontSize: '0.82rem', fontWeight: 600,
                  color: isDark ? '#F1F5F9' : '#0F172A',
                  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                }}>
                  {activeDoc.name}
                </Typography>
                <Typography sx={{ fontSize: '0.65rem', color: 'text.disabled' }}>
                  {activeDoc.original_filename} · {formatFileSize(activeDoc.file_size)}
                  {activeDoc.page_count ? ` · ${activeDoc.page_count} pages` : ''}
                  {activeDoc.word_count ? ` · ${activeDoc.word_count.toLocaleString()} words` : ''}
                </Typography>
              </Box>

              {/* Read-only badge */}
              <Chip
                label="Read Only"
                size="small"
                sx={{
                  height: 18, fontSize: '0.6rem', fontWeight: 700,
                  bgcolor: alpha('#F59E0B', 0.1), color: '#F59E0B',
                  '& .MuiChip-label': { px: 0.8 },
                }}
              />

              {/* Reload */}
              <Tooltip title="Reload preview">
                <IconButton size="small" onClick={() => setIframeKey(k => k + 1)}
                  sx={{ color: 'text.disabled', '&:hover': { color: theme.palette.primary.main } }}>
                  <RefreshOutlined sx={{ fontSize: 15 }} />
                </IconButton>
              </Tooltip>

              {/* Download */}
              <Tooltip title="Download file">
                <IconButton
                  size="small"
                  component="a"
                  href={documentsApi.downloadUrl(activeDoc.id)}
                  sx={{ color: 'text.disabled', '&:hover': { color: theme.palette.primary.main } }}
                >
                  <Download sx={{ fontSize: 15 }} />
                </IconButton>
              </Tooltip>

              {/* Open in new tab */}
              <Tooltip title="Open in new tab">
                <IconButton
                  size="small"
                  component="a"
                  href={documentsApi.viewUrl(activeDoc.id)}
                  target="_blank"
                  rel="noopener noreferrer"
                  sx={{ color: 'text.disabled', '&:hover': { color: theme.palette.primary.main } }}
                >
                  <OpenInNew sx={{ fontSize: 15 }} />
                </IconButton>
              </Tooltip>

              {/* Close */}
              <Tooltip title="Close preview (Esc)">
                <IconButton size="small" onClick={() => setActiveDoc(null)}
                  sx={{ color: 'text.disabled', '&:hover': { color: theme.palette.error.main } }}>
                  <CloseIcon sx={{ fontSize: 15 }} />
                </IconButton>
              </Tooltip>
            </Box>

            {/* ── Preview content ── */}
            <Box sx={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
              {canInline ? (
                /* Native browser render: PDF, images, plain-text */
                activeDoc.mime_type.startsWith('image/') ? (
                  <Box sx={{ height: '100%', overflow: 'auto', display: 'flex', justifyContent: 'center', alignItems: 'flex-start', p: 3 }}>
                    <img
                      key={iframeKey}
                      src={documentsApi.viewUrl(activeDoc.id)}
                      alt={activeDoc.name}
                      style={{ maxWidth: '100%', maxHeight: '100%', borderRadius: 8, userSelect: 'none' }}
                    />
                  </Box>
                ) : (
                <iframe
                    key={iframeKey}
                    src={documentsApi.viewUrl(activeDoc.id)}
                    title={activeDoc.name}
                    style={{ width: '100%', height: '100%', border: 'none', display: 'block' }}
                  />
                )
              ) : (
                /* Extracted-text fallback: DOCX, XLSX, CSV */
                <Box sx={{ height: '100%', overflow: 'auto', px: 4, py: 3 }}>
                  {/* Non-inline notice */}
                  <Box sx={{
                    display: 'flex', alignItems: 'center', gap: 1.5, mb: 3,
                    p: 1.5, borderRadius: '7px',
                    bgcolor: isDark ? alpha('#F59E0B', 0.08) : alpha('#F59E0B', 0.06),
                    border: `1px solid ${alpha('#F59E0B', 0.22)}`,
                  }}>
                    <MimeIcon sx={{ fontSize: 16, color: mime?.color }} />
                    <Typography sx={{ fontSize: '0.78rem', color: isDark ? '#FCD34D' : '#92400E', flex: 1 }}>
                      <strong>{activeDoc.mime_type}</strong> cannot render inline — showing extracted text below.
                    </Typography>
                    <Box
                      component="a"
                      href={documentsApi.downloadUrl(activeDoc.id)}
                      sx={{ fontSize: '0.72rem', fontWeight: 600, color: theme.palette.primary.main, textDecoration: 'none', '&:hover': { textDecoration: 'underline' } }}
                    >
                      Download ↗
                    </Box>
                  </Box>
                  <TextPreview docId={activeDoc.id} />
                </Box>
              )}
            </Box>
          </>
        ) : (
          /* Empty state — no doc selected yet */
          <Box sx={{
            flex: 1, display: 'flex', flexDirection: 'column',
            justifyContent: 'center', alignItems: 'center', gap: 2,
          }}>
            <Box sx={{
              width: 72, height: 72, borderRadius: '16px',
              bgcolor: isDark ? alpha(theme.palette.primary.main, 0.08) : alpha(theme.palette.primary.main, 0.05),
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              boxShadow: `0 0 0 1px ${alpha(theme.palette.primary.main, 0.12)}`,
            }}>
              <Article sx={{ fontSize: 34, color: alpha(theme.palette.primary.main, 0.35) }} />
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography sx={{ fontWeight: 600, fontSize: '0.95rem', color: isDark ? '#E2E8F0' : '#0F172A', mb: 0.5 }}>
                No file open
              </Typography>
              <Typography sx={{ fontSize: '0.8rem', color: 'text.disabled' }}>
                Select a document from the panel on the left to preview it here.
              </Typography>
            </Box>
          </Box>
        )}
      </Box>
    </Box>
  );
}
