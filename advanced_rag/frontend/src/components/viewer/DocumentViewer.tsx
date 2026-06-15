/**
 * DocumentViewer — VS Code–style floating panel with tabbed open documents.
 *
 * Features:
 *  - Tab bar (open / close individual tabs)
 *  - Read-only inline file rendering via <iframe> (native PDF, images, text)
 *  - Falls back to extracted-text preview for unsupported types (DOCX, XLSX, CSV)
 *  - Drag-to-resize height handle
 *  - Keyboard: Escape closes active tab
 */

import { useEffect, useRef, useState, useCallback } from 'react';
import {
  Box,
  IconButton,
  Tooltip,
  Typography,
  CircularProgress,
  alpha,
} from '@mui/material';
import {
  Close as CloseIcon,
  CloseFullscreen,
  OpenInFull,
  Article,
  FolderOff,
  Download,
} from '@mui/icons-material';
import { useTheme } from '@mui/material/styles';
import { useDocViewerStore } from '@/stores/useDocViewerStore';
import { documentsApi } from '@/api/documents';
import { getMimeInfo } from '@/utils/mimeIcons';
import { useQuery } from '@tanstack/react-query';

// ── Inline-renderable MIME types ──────────────────────────────────────────────
const INLINE_MIME_TYPES = new Set([
  'application/pdf',
  'text/plain',
  'image/png',
  'image/jpeg',
  'image/jpg',
  'image/gif',
  'image/webp',
  'image/tiff',
  'image/bmp',
]);

// ── Text-preview fallback for non-inline types ────────────────────────────────
function TextFallback({ docId }: { docId: string }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { data, isLoading } = useQuery({
    queryKey: ['document', docId, 'preview'],
    queryFn: () => documentsApi.preview(docId),
    staleTime: 5 * 60_000,
  });

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', pt: 8 }}>
        <CircularProgress size={28} thickness={3} />
      </Box>
    );
  }

  const pages = data?.pages ?? [];

  if (!pages.length) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', pt: 8, gap: 1 }}>
        <FolderOff sx={{ fontSize: 40, color: 'text.disabled' }} />
        <Typography sx={{ fontSize: '0.85rem', color: 'text.disabled', fontStyle: 'italic' }}>
          No extracted text available for this document.
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5, pb: 4 }}>
      {pages.map((p, i) => (
        <Box key={i}>
          {/* Page divider */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
            <Box sx={{ height: 1, flex: 1, bgcolor: isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.08)' }} />
            <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color: 'text.disabled', textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap' }}>
              Page {p.page_number}{p.word_count ? ` · ${p.word_count} words` : ''}
            </Typography>
            <Box sx={{ height: 1, flex: 1, bgcolor: isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.08)' }} />
          </Box>
          {/* Content block */}
          <Box sx={{
            p: 2.5, borderRadius: '6px',
            border: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)'}`,
            bgcolor: isDark ? alpha('#000', 0.15) : alpha('#3B82F6', 0.015),
            fontFamily: '"Inter", "Roboto Mono", monospace',
            fontSize: '0.84rem', lineHeight: 1.9,
            color: isDark ? '#CBD5E1' : '#334155',
            whiteSpace: 'pre-wrap', wordBreak: 'break-word',
            userSelect: 'text',
          }}>
            {p.content}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

// ── Inline file frame ─────────────────────────────────────────────────────────
function InlineFrame({ url, mimeType, page }: { url: string; mimeType: string; page?: number | null }) {
  const [loading, setLoading] = useState(true);
  // Native PDF viewers honour the #page=N fragment to jump to a cited page.
  const src = mimeType === 'application/pdf' && page ? `${url}#page=${page}` : url;

  if (mimeType.startsWith('image/')) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'flex-start', p: 2, overflow: 'auto', height: '100%' }}>
        <img
          src={url}
          alt="Document preview"
          onLoad={() => setLoading(false)}
          style={{ maxWidth: '100%', borderRadius: 8, userSelect: 'none', pointerEvents: 'none' }}
        />
      </Box>
    );
  }

  return (
    <Box sx={{ position: 'relative', width: '100%', height: '100%' }}>
      {loading && (
        <Box sx={{ position: 'absolute', inset: 0, display: 'flex', justifyContent: 'center', alignItems: 'center', zIndex: 2 }}>
          <CircularProgress size={32} thickness={3} />
        </Box>
      )}
      <iframe
        src={src}
        title="Document viewer"
        onLoad={() => setLoading(false)}
        style={{
          width: '100%',
          height: '100%',
          border: 'none',
          display: 'block',
          opacity: loading ? 0 : 1,
          transition: 'opacity 0.3s',
        }}
        sandbox="allow-scripts allow-same-origin"
      />
    </Box>
  );
}

// ── Main DocumentViewer component ─────────────────────────────────────────────
const MIN_HEIGHT = 280;
const DEFAULT_HEIGHT = 500;
const MAX_HEIGHT = 900;

export default function DocumentViewer() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { openTabs, activeTabId, closeTab, setActive, jump, clearJump } = useDocViewerStore();
  const [panelHeight, setPanelHeight] = useState(DEFAULT_HEIGHT);
  const [expanded, setExpanded] = useState(false);
  const dragRef = useRef<{ startY: number; startH: number } | null>(null);

  const activeTab = openTabs.find((t) => t.id === activeTabId) ?? null;
  const canInline = activeTab ? INLINE_MIME_TYPES.has(activeTab.mimeType) : false;
  const jumpForActive = jump && activeTab && jump.docId === activeTab.id ? jump : null;

  // ── Keyboard: Escape closes active tab ──────────────────────────────────
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && activeTabId) closeTab(activeTabId);
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [activeTabId, closeTab]);

  // ── Drag-to-resize ───────────────────────────────────────────────────────
  const onDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    dragRef.current = { startY: e.clientY, startH: panelHeight };
    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current) return;
      const delta = dragRef.current.startY - ev.clientY; // dragging up = bigger
      const next = Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, dragRef.current.startH + delta));
      setPanelHeight(next);
    };
    const onUp = () => {
      dragRef.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, [panelHeight]);

  if (!openTabs.length) return null;

  const effectiveHeight = expanded ? '100vh' : panelHeight;
  const mime = activeTab ? getMimeInfo(activeTab.mimeType) : null;
  const MimeIcon = mime?.icon ?? Article;

  return (
    <Box
      sx={{
        position: 'fixed',
        bottom: 0,
        left: 0,
        right: 0,
        zIndex: 1200,
        height: effectiveHeight,
        display: 'flex',
        flexDirection: 'column',
        bgcolor: isDark ? '#16181C' : '#FFFFFF',
        borderTop: `1px solid ${theme.palette.divider}`,
        boxShadow: isDark
          ? '0 -2px 8px rgba(0,0,0,0.4)'
          : '0 -2px 8px rgba(0,0,0,0.06)',
        transition: expanded ? 'height 0.25s ease' : undefined,
      }}
    >
      {/* ── Drag handle ── */}
      {!expanded && (
        <Box
          onMouseDown={onDragStart}
          sx={{
            height: 5,
            cursor: 'row-resize',
            bgcolor: 'transparent',
            flexShrink: 0,
            '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.35) },
            transition: 'background-color 0.15s',
          }}
        />
      )}

      {/* ── Tab Bar ── */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          borderBottom: `1px solid ${isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.08)'}`,
          bgcolor: isDark ? '#060B14' : '#F8F9FB',
          flexShrink: 0,
          overflowX: 'auto',
          '&::-webkit-scrollbar': { height: 3 },
          '&::-webkit-scrollbar-thumb': { bgcolor: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.15)', borderRadius: 2 },
        }}
      >
        {/* Tabs */}
        <Box sx={{ display: 'flex', alignItems: 'stretch', flex: 1, minWidth: 0 }}>
          {openTabs.map((tab) => {
            const isActive = tab.id === activeTabId;
            const tabMime = getMimeInfo(tab.mimeType);
            const TabIcon = tabMime.icon;
            return (
              <Box
                key={tab.id}
                onClick={() => setActive(tab.id)}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.75,
                  px: 1.5, py: 0.75,
                  cursor: 'pointer',
                  borderRight: `1px solid ${isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.06)'}`,
                  bgcolor: isActive
                    ? (isDark ? '#0D1117' : '#FFFFFF')
                    : 'transparent',
                  borderBottom: isActive
                    ? `2px solid ${theme.palette.primary.main}`
                    : '2px solid transparent',
                  transition: 'all 0.15s',
                  maxWidth: 220,
                  position: 'relative',
                  '&:hover .close-btn': { opacity: 1 },
                  '&:hover': {
                    bgcolor: isActive
                      ? undefined
                      : (isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)'),
                  },
                }}
              >
                <TabIcon sx={{ fontSize: 14, color: tabMime.color, flexShrink: 0 }} />
                <Typography
                  sx={{
                    fontSize: '0.76rem', fontWeight: isActive ? 600 : 400,
                    color: isActive ? (isDark ? '#E2E8F0' : '#0F172A') : 'text.secondary',
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    maxWidth: 140, flexShrink: 1,
                  }}
                >
                  {tab.name}
                </Typography>
                <IconButton
                  className="close-btn"
                  size="small"
                  onClick={(e) => { e.stopPropagation(); closeTab(tab.id); }}
                  sx={{
                    opacity: isActive ? 0.7 : 0,
                    width: 16, height: 16, flexShrink: 0, p: 0,
                    color: 'text.secondary',
                    borderRadius: '3px',
                    transition: 'opacity 0.15s, background-color 0.15s',
                    '&:hover': { bgcolor: alpha(theme.palette.error.main, 0.15), color: theme.palette.error.main, opacity: 1 },
                  }}
                >
                  <CloseIcon sx={{ fontSize: 11 }} />
                </IconButton>
              </Box>
            );
          })}
        </Box>

        {/* Right controls */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, px: 1, flexShrink: 0 }}>
          {/* Download active file */}
          {activeTab && (
            <Tooltip title="Download file">
              <IconButton
                size="small"
                component="a"
                href={documentsApi.downloadUrl(activeTab.id)}
                sx={{ color: 'text.secondary', width: 28, height: 28, '&:hover': { color: theme.palette.primary.main } }}
              >
                <Download sx={{ fontSize: 15 }} />
              </IconButton>
            </Tooltip>
          )}
          {/* Expand / collapse */}
          <Tooltip title={expanded ? 'Collapse' : 'Expand to full screen'}>
            <IconButton
              size="small"
              onClick={() => setExpanded((v) => !v)}
              sx={{ color: 'text.secondary', width: 28, height: 28, '&:hover': { color: theme.palette.primary.main } }}
            >
              {expanded ? <CloseFullscreen sx={{ fontSize: 15 }} /> : <OpenInFull sx={{ fontSize: 15 }} />}
            </IconButton>
          </Tooltip>
          {/* Close active tab */}
          {activeTabId && (
            <Tooltip title="Close tab (Esc)">
              <IconButton
                size="small"
                onClick={() => closeTab(activeTabId)}
                sx={{ color: 'text.secondary', width: 28, height: 28, '&:hover': { color: theme.palette.error.main } }}
              >
                <CloseIcon sx={{ fontSize: 15 }} />
              </IconButton>
            </Tooltip>
          )}
        </Box>
      </Box>

      {/* ── Content Area ── */}
      <Box sx={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
        {/* Cited-passage banner (from a citation "View source" click) */}
        {jumpForActive?.highlight && (
          <Box sx={{
            position: 'absolute', top: 8, left: 8, right: 8, zIndex: 5,
            p: 1.25, borderRadius: '6px',
            bgcolor: isDark ? alpha(theme.palette.primary.main, 0.16) : alpha(theme.palette.primary.main, 0.08),
            border: `1px solid ${alpha(theme.palette.primary.main, 0.4)}`,
            display: 'flex', alignItems: 'flex-start', gap: 1,
            boxShadow: '0 2px 10px rgba(0,0,0,0.12)',
          }}>
            <Typography sx={{ fontSize: '0.75rem', color: 'text.secondary', flex: 1 }}>
              <strong style={{ color: theme.palette.primary.main }}>
                Cited passage{jumpForActive.page ? ` · p.${jumpForActive.page}` : ''}:
              </strong>{' '}
              “{jumpForActive.highlight.slice(0, 280)}{jumpForActive.highlight.length > 280 ? '…' : ''}”
            </Typography>
            <IconButton size="small" onClick={clearJump} sx={{ p: 0.25, mt: -0.25 }}>
              <CloseIcon sx={{ fontSize: 13 }} />
            </IconButton>
          </Box>
        )}
        {!activeTab ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100%', color: 'text.disabled' }}>
            <Typography sx={{ fontSize: '0.85rem' }}>Select a tab to view its content</Typography>
          </Box>
        ) : canInline ? (
          /* Native browser rendering (PDF, image, text) */
          <InlineFrame
            key={activeTab.id}
            url={documentsApi.viewUrl(activeTab.id)}
            mimeType={activeTab.mimeType}
          />
        ) : (
          /* Extracted text fallback (DOCX, XLSX, CSV) */
          <Box sx={{ height: '100%', overflow: 'auto', px: 3, pt: 2 }}>
            {/* Non-inline banner */}
            <Box sx={{
              display: 'flex', alignItems: 'center', gap: 1.5, mb: 2.5,
              p: 1.25, borderRadius: '6px',
              bgcolor: isDark ? alpha('#F59E0B', 0.08) : alpha('#F59E0B', 0.06),
              border: `1px solid ${alpha('#F59E0B', 0.2)}`,
            }}>
              <MimeIcon sx={{ fontSize: 16, color: mime?.color }} />
              <Typography sx={{ fontSize: '0.78rem', color: isDark ? '#FCD34D' : '#92400E', flex: 1 }}>
                <strong>{activeTab.mimeType}</strong> cannot be rendered directly. Showing extracted text below.
              </Typography>
              <Box
                component="a"
                href={documentsApi.downloadUrl(activeTab.id)}
                sx={{
                  fontSize: '0.72rem', fontWeight: 600,
                  color: theme.palette.primary.main,
                  textDecoration: 'none',
                  '&:hover': { textDecoration: 'underline' },
                }}
              >
                Download original ↗
              </Box>
            </Box>
            <TextFallback docId={activeTab.id} />
          </Box>
        )}
      </Box>
    </Box>
  );
}
