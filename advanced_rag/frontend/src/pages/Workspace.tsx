/**
 * Workspace — the primary split-panel view.
 *
 * ┌──────────────┬──────────────────────────┬────────────────┐
 * │  Sidebar     │   Document Viewer        │  AI Chat       │
 * │  (220px)     │   (flex)                 │  (360px)       │
 * │  Docs/Chats  │   PDF / Content          │  Context Q&A   │
 * └──────────────┴──────────────────────────┴────────────────┘
 *
 * All three panels are resizable via drag handles.
 */

import { useCallback, useState, useEffect } from 'react';
import {
  Box,
  Typography,
  IconButton,
  Tooltip,
  Chip,
  CircularProgress,
  alpha,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Article,
  Close as CloseIcon,
  Download,
  OpenInNew,
  RefreshOutlined,
  FolderOff,
  AutoAwesomeRounded,
} from '@mui/icons-material';
import { useQuery } from '@tanstack/react-query';

import { useWorkspaceStore } from '@/stores/useWorkspaceStore';
import { documentsApi } from '@/api/documents';
import { getMimeInfo } from '@/utils/mimeIcons';
import { formatFileSize } from '@/utils/formatters';
import WorkspaceSidebar from '@/components/workspace/WorkspaceSidebar';
import WorkspaceChat from '@/components/workspace/WorkspaceChat';
import SelectionToolbar from '@/components/workspace/SelectionToolbar';

// Inline-renderable MIME types
const INLINE_MIME = new Set([
  'application/pdf', 'text/plain', 'text/csv', 'text/html',
  'image/png', 'image/jpeg', 'image/jpg', 'image/gif', 'image/webp', 'image/tiff',
]);

// ── Drag Handle ──────────────────────────────────────────────────────────────
function DragHandle({
  onDragStart,
  onDrag,
  onDragEnd,
}: {
  onDragStart: () => number;
  onDrag: (startWidth: number, deltaX: number) => void;
  onDragEnd?: () => void;
}) {
  const theme = useTheme();
  const [dragging, setDragging] = useState(false);

  const handleMouseDown = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const startX = e.clientX;
      const startWidth = onDragStart();
      setDragging(true);

      document.body.style.userSelect = 'none';
      document.body.style.cursor = 'col-resize';

      const onMove = (ev: MouseEvent) => {
        ev.preventDefault();
        onDrag(startWidth, ev.clientX - startX);
      };

      const onUp = () => {
        setDragging(false);
        document.body.style.userSelect = '';
        document.body.style.cursor = '';
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
        onDragEnd?.();
      };

      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    },
    [onDragStart, onDrag, onDragEnd],
  );

  return (
    <Box
      onMouseDown={handleMouseDown}
      sx={{
        width: 5,
        flexShrink: 0,
        cursor: 'col-resize',
        position: 'relative',
        zIndex: 10,
        '&::after': {
          content: '""',
          position: 'absolute',
          top: 0, bottom: 0,
          left: 1, right: 1,
          borderRadius: 1,
          bgcolor: dragging
            ? alpha(theme.palette.primary.main, 0.5)
            : 'transparent',
          transition: dragging ? 'none' : 'background-color 0.15s',
        },
        '&:hover::after': {
          bgcolor: alpha(theme.palette.primary.main, 0.3),
        },
      }}
    />
  );
}

// ── Text Preview (for non-inline MIME types) ────────────────────────────────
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
      <Box sx={{ display: 'flex', justifyContent: 'center', pt: 8 }}>
        <CircularProgress size={24} thickness={3} />
      </Box>
    );
  }

  const pages = data?.pages ?? [];
  if (!pages.length) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', pt: 10, gap: 1 }}>
        <FolderOff sx={{ fontSize: 36, color: 'text.disabled' }} />
        <Typography sx={{ fontSize: '0.8rem', color: 'text.disabled' }}>No extracted text available.</Typography>
      </Box>
    );
  }

  const divider = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.08)';

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3, p: 3 }}>
      {pages.map((p, i) => (
        <Box key={i}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
            <Box sx={{ height: 1, flex: 1, bgcolor: divider }} />
            <Typography sx={{ fontSize: '0.6rem', fontWeight: 700, color: 'text.disabled', textTransform: 'uppercase', letterSpacing: '0.1em' }}>
              Page {p.page_number}{p.word_count ? ` · ${p.word_count} words` : ''}
            </Typography>
            <Box sx={{ height: 1, flex: 1, bgcolor: divider }} />
          </Box>
          <PageContentBlock
            content={p.content}
            divider={divider}
            isDark={isDark}
          />
        </Box>
      ))}
    </Box>
  );
}

/** Single page content block with "Explain this" hover button */
function PageContentBlock({ content, divider, isDark }: { content: string; divider: string; isDark: boolean }) {
  const theme = useTheme();
  const setSelectedText = useWorkspaceStore((s) => s.setSelectedText);

  // Take first ~200 chars for the explain prompt
  const snippet = content.length > 200 ? content.slice(0, 200) + '…' : content;

  return (
    <Box
      sx={{
        position: 'relative',
        p: 2.5, borderRadius: '6px',
        border: `1px solid ${divider}`,
        bgcolor: isDark ? alpha('#000', 0.18) : alpha('#3B82F6', 0.015),
        fontSize: '0.84rem', lineHeight: 1.9,
        color: isDark ? '#CBD5E1' : '#334155',
        whiteSpace: 'pre-wrap', wordBreak: 'break-word',
        '&:hover .explain-btn': { opacity: 1 },
      }}
    >
      {content}
      {/* Explain this hover button */}
      <Tooltip title="Explain this section">
        <IconButton
          className="explain-btn"
          size="small"
          onClick={() => setSelectedText(snippet)}
          sx={{
            position: 'absolute', top: 6, right: 6,
            opacity: 0, transition: 'opacity 0.15s',
            bgcolor: isDark ? alpha(theme.palette.primary.main, 0.15) : alpha(theme.palette.primary.main, 0.08),
            color: theme.palette.primary.main,
            width: 24, height: 24,
            '&:hover': {
              bgcolor: alpha(theme.palette.primary.main, 0.25),
            },
          }}
        >
          <AutoAwesomeRounded sx={{ fontSize: 13 }} />
        </IconButton>
      </Tooltip>
    </Box>
  );
}

// ── Main Workspace Component ─────────────────────────────────────────────────
export default function Workspace() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const activeDocument = useWorkspaceStore((s) => s.activeDocument);
  const setActiveDocument = useWorkspaceStore((s) => s.setActiveDocument);
  const openTabs = useWorkspaceStore((s) => s.openTabs);
  const openDocument = useWorkspaceStore((s) => s.openDocument);
  const closeTab = useWorkspaceStore((s) => s.closeTab);
  const sidebarWidth = useWorkspaceStore((s) => s.sidebarWidth);
  const setSidebarWidth = useWorkspaceStore((s) => s.setSidebarWidth);
  const chatPanelWidth = useWorkspaceStore((s) => s.chatPanelWidth);
  const setChatPanelWidth = useWorkspaceStore((s) => s.setChatPanelWidth);
  const chatPanelOpen = useWorkspaceStore((s) => s.chatPanelOpen);
  const scrollToPage = useWorkspaceStore((s) => s.scrollToPage);
  const setScrollToPage = useWorkspaceStore((s) => s.setScrollToPage);

  const [iframeKey, setIframeKey] = useState(0);
  const [pdfPage, setPdfPage] = useState<number | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  // React to citation-driven page scrolling
  useEffect(() => {
    if (scrollToPage && activeDocument) {
      queueMicrotask(() => {
        setPdfPage(scrollToPage);
        setIframeKey((k) => k + 1); // Force iframe reload with new page
        setScrollToPage(null); // Clear after consuming
      });
    }
  }, [scrollToPage, activeDocument, setScrollToPage]);

  // ── Sidebar drag: captures start width, computes new width from delta ──
  const handleSidebarDragStart = useCallback(() => {
    setIsDragging(true);
    return sidebarWidth;
  }, [sidebarWidth]);
  const handleSidebarDrag = useCallback((_startWidth: number, deltaX: number) => {
    const newW = Math.min(400, Math.max(160, _startWidth + deltaX));
    setSidebarWidth(newW);
  }, [setSidebarWidth]);

  // ── Chat panel drag: inverted (drag left = wider) ──
  const handleChatDragStart = useCallback(() => {
    setIsDragging(true);
    return chatPanelWidth;
  }, [chatPanelWidth]);
  const handleChatDrag = useCallback((_startWidth: number, deltaX: number) => {
    const newW = Math.min(600, Math.max(280, _startWidth - deltaX));
    setChatPanelWidth(newW);
  }, [setChatPanelWidth]);

  const handleDragEnd = useCallback(() => setIsDragging(false), []);

  // ── Keyboard shortcuts: Ctrl+K → focus chat, Esc → close doc ──────
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Ctrl+K → focus chat input
      if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
        e.preventDefault();
        const textarea = document.querySelector('[data-workspace-chat-input]') as HTMLTextAreaElement | null;
        textarea?.focus();
      }
      // Esc → close active document
      if (e.key === 'Escape' && activeDocument) {
        setActiveDocument(null);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeDocument, setActiveDocument]);

  const canInline = activeDocument ? INLINE_MIME.has(activeDocument.mime_type) : false;
  const mime = activeDocument ? getMimeInfo(activeDocument.mime_type) : null;
  const MimeIcon = mime?.icon ?? Article;

  const bgMain = isDark ? '#0A0E17' : '#FFFFFF';
  const border = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)';

  return (
    <Box
      sx={{
        display: 'flex',
        flex: 1,
        minHeight: 0,
        overflow: 'hidden',
        bgcolor: bgMain,
      }}
    >
      {/* ═══ LEFT: Sidebar ═══ */}
      <Box sx={{ width: sidebarWidth, flexShrink: 0, minWidth: 160 }}>
        <WorkspaceSidebar />
      </Box>

      <DragHandle onDragStart={handleSidebarDragStart} onDrag={handleSidebarDrag} onDragEnd={handleDragEnd} />

      {/* ═══ CENTER: Document Viewer with Tabs ═══ */}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0, overflow: 'hidden' }}>
        {/* ── Tab Bar (VS Code style) ──────────────────────────────────── */}
        {openTabs.length > 0 && (
          <Box
            sx={{
              display: 'flex', alignItems: 'stretch',
              bgcolor: isDark ? '#0D1117' : '#F0F2F5',
              borderBottom: `1px solid ${border}`,
              flexShrink: 0,
              overflowX: 'auto',
              '&::-webkit-scrollbar': { height: 0 },
            }}
          >
            {openTabs.map((tab) => {
              const isActive = tab.id === activeDocument?.id;
              const tabMime = getMimeInfo(tab.mime_type);
              const TabIcon = tabMime?.icon ?? Article;

              return (
                <Box
                  key={tab.id}
                  onClick={() => openDocument(tab)}
                  sx={{
                    display: 'flex', alignItems: 'center', gap: 0.6,
                    px: 1.25, py: 0.5,
                    minWidth: 0, maxWidth: 180,
                    cursor: 'pointer',
                    bgcolor: isActive
                      ? (isDark ? '#161B22' : '#FFFFFF')
                      : 'transparent',
                    borderTop: isActive
                      ? `2px solid ${theme.palette.primary.main}`
                      : '2px solid transparent',
                    borderRight: `1px solid ${border}`,
                    transition: 'all 0.1s',
                    '&:hover': {
                      bgcolor: isActive
                        ? (isDark ? '#161B22' : '#FFFFFF')
                        : isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)',
                    },
                    '&:hover .tab-close': { opacity: 1 },
                  }}
                >
                  <TabIcon sx={{ fontSize: 14, color: tabMime?.color ?? 'text.disabled', flexShrink: 0 }} />
                  <Typography
                    sx={{
                      fontSize: '0.72rem',
                      fontWeight: isActive ? 600 : 400,
                      color: isActive ? theme.palette.text.primary : 'text.secondary',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                      flex: 1,
                    }}
                  >
                    {tab.name}
                  </Typography>
                  <IconButton
                    className="tab-close"
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation();
                      closeTab(tab.id);
                    }}
                    sx={{
                      p: 0.15, flexShrink: 0,
                      opacity: isActive ? 0.6 : 0,
                      transition: 'opacity 0.1s',
                      color: 'text.disabled',
                      '&:hover': { color: 'error.main', opacity: 1 },
                    }}
                  >
                    <CloseIcon sx={{ fontSize: 12 }} />
                  </IconButton>
                </Box>
              );
            })}
          </Box>
        )}

        {activeDocument ? (
          <>
            {/* Viewer toolbar */}
            <Box
              sx={{
                display: 'flex', alignItems: 'center', gap: 0.75,
                px: 1.5, py: 0.4,
                borderBottom: `1px solid ${border}`,
                bgcolor: isDark ? alpha('#0D1117', 0.9) : alpha('#F8F9FB', 0.95),
                backdropFilter: 'blur(12px)',
                flexShrink: 0,
              }}
            >
              <MimeIcon sx={{ fontSize: 14, color: mime?.color, flexShrink: 0 }} />
              <Typography sx={{ flex: 1, fontSize: '0.62rem', color: 'text.disabled', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {activeDocument.original_filename} · {formatFileSize(activeDocument.file_size)}
                {activeDocument.page_count ? ` · ${activeDocument.page_count} pages` : ''}
              </Typography>

              <Chip label="Read Only" size="small" sx={{ height: 16, fontSize: '0.52rem', fontWeight: 700, bgcolor: alpha('#F59E0B', 0.1), color: '#F59E0B' }} />

              <Tooltip title="Reload">
                <IconButton size="small" onClick={() => setIframeKey((k) => k + 1)} sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'primary.main' } }}>
                  <RefreshOutlined sx={{ fontSize: 13 }} />
                </IconButton>
              </Tooltip>
              <Tooltip title="Download">
                <IconButton size="small" component="a" href={documentsApi.downloadUrl(activeDocument.id)} sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'primary.main' } }}>
                  <Download sx={{ fontSize: 13 }} />
                </IconButton>
              </Tooltip>
              <Tooltip title="Open in new tab">
                <IconButton size="small" component="a" href={documentsApi.viewUrl(activeDocument.id)} target="_blank" rel="noopener" sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'primary.main' } }}>
                  <OpenInNew sx={{ fontSize: 13 }} />
                </IconButton>
              </Tooltip>
            </Box>

            {/* Viewer content */}
            <Box sx={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
              {/* Invisible overlay to block iframe mouse events during drag */}
              {isDragging && (
                <Box
                  sx={{
                    position: 'absolute',
                    inset: 0,
                    zIndex: 5,
                    cursor: 'col-resize',
                  }}
                />
              )}
              {canInline ? (
                activeDocument.mime_type.startsWith('image/') ? (
                  <Box sx={{ height: '100%', overflow: 'auto', display: 'flex', justifyContent: 'center', alignItems: 'flex-start', p: 3 }}>
                    <img
                      key={iframeKey}
                      src={documentsApi.viewUrl(activeDocument.id)}
                      alt={activeDocument.name}
                      style={{ maxWidth: '100%', maxHeight: '100%', borderRadius: 8 }}
                    />
                  </Box>
                ) : (
                  <iframe
                    key={iframeKey}
                    src={`${documentsApi.viewUrl(activeDocument.id)}${pdfPage ? `#page=${pdfPage}` : ''}`}
                    title={activeDocument.name}
                    style={{ width: '100%', height: '100%', border: 'none', display: 'block' }}
                  />
                )
              ) : (
                <Box sx={{ height: '100%', overflow: 'auto' }}>
                  <SelectionToolbar>
                    <TextPreview docId={activeDocument.id} />
                  </SelectionToolbar>
                </Box>
              )}
            </Box>
          </>
        ) : (
          /* Empty state */
          <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', gap: 2 }}>
            <Box sx={{
              width: 64, height: 64, borderRadius: '14px',
              bgcolor: alpha(theme.palette.primary.main, isDark ? 0.08 : 0.05),
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              boxShadow: `0 0 0 1px ${alpha(theme.palette.primary.main, 0.1)}`,
            }}>
              <Article sx={{ fontSize: 30, color: alpha(theme.palette.primary.main, 0.35) }} />
            </Box>
            <Typography sx={{ fontWeight: 600, fontSize: '0.9rem' }}>
              Select a document
            </Typography>
            <Typography sx={{ fontSize: '0.75rem', color: 'text.disabled' }}>
              Choose a document from the sidebar to view and ask questions
            </Typography>
          </Box>
        )}
      </Box>

      {/* ═══ RIGHT: AI Chat ═══ */}
      {chatPanelOpen && (
        <>
          <DragHandle onDragStart={handleChatDragStart} onDrag={handleChatDrag} onDragEnd={handleDragEnd} />
          <Box sx={{ width: chatPanelWidth, flexShrink: 0, minWidth: 280 }}>
            <WorkspaceChat />
          </Box>
        </>
      )}
    </Box>
  );
}
