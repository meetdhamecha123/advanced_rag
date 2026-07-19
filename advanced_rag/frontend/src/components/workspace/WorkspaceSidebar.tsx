/**
 * WorkspaceSidebar — Premium VS Code/Linear-inspired sidebar.
 * Matches Database page design system: same section headers, left-border active state,
 * compact 40px top row, lucide icons, thin scrollbar.
 */

import { useState, useCallback } from 'react';
import {
  Box, Typography, IconButton, Checkbox, InputBase,
  CircularProgress, alpha, Tooltip,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  FileText, Files, MessageSquare, Plus, Trash2,
  CheckSquare, Square, Search, X,
} from 'lucide-react';
import {
  PictureAsPdf, Description, TextSnippet,
  Image as ImageIcon, TableChart, InsertDriveFile,
} from '@mui/icons-material';
import { useWorkspaceStore, type SidebarTab } from '@/stores/useWorkspaceStore';
import { useUIStore } from '@/stores/useUIStore';
import { useDocuments } from '@/hooks/useDocuments';
import { useChatSessions, useCreateSession, useDeleteSession } from '@/hooks/useChatSessions';
import { formatDate, formatFileSize } from '@/utils/formatters';
import type { DocumentMetadata } from '@/types/document';

/* ── File Type Icons & Colors ───────────────────────────────────────────────── */
function getFileInfo(mimeType: string): { icon: typeof PictureAsPdf; color: string; label: string } {
  if (mimeType === 'application/pdf') return { icon: PictureAsPdf, color: '#EF4444', label: 'PDF' };
  if (mimeType.includes('word') || mimeType.includes('document')) return { icon: Description, color: '#3B82F6', label: 'DOC' };
  if (mimeType.includes('text')) return { icon: TextSnippet, color: '#10B981', label: 'TXT' };
  if (mimeType.startsWith('image/')) return { icon: ImageIcon, color: '#A855F7', label: 'IMG' };
  if (mimeType.includes('csv') || mimeType.includes('spreadsheet') || mimeType.includes('excel'))
    return { icon: TableChart, color: '#22C55E', label: 'CSV' };
  return { icon: InsertDriveFile, color: '#6B7280', label: 'FILE' };
}

/* ── Documents Tab ─────────────────────────────────────────────────────────── */
function DocumentsList({ activeDocId, onSelect }: { activeDocId: string | null; onSelect: (doc: DocumentMetadata | null) => void }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { data } = useDocuments(1, 100, 'indexed');
  const docs = data?.documents ?? [];

  const selectedDocIds = useWorkspaceStore((s) => s.selectedDocIds);
  const toggleDocSelection = useWorkspaceStore((s) => s.toggleDocSelection);
  const setSelectedDocIds = useWorkspaceStore((s) => s.setSelectedDocIds);

  // File filter (name / original filename) — same UX as the old Viewer's "Filter files".
  const [filter, setFilter] = useState('');
  const q = filter.trim().toLowerCase();
  const shown = q
    ? docs.filter((d) => `${d.name} ${d.original_filename ?? ''}`.toLowerCase().includes(q))
    : docs;

  const allSelected = docs.length > 0 && docs.every((d) => selectedDocIds.includes(d.id));
  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  return (
    <Box sx={{ py: 0.5 }}>
      {/* Section header */}
      <Box sx={{
        px: 1.5, py: 0.85,
        display: 'flex', alignItems: 'center', gap: 0.5,
        borderBottom: `1px solid ${border}`, flexShrink: 0,
      }}>
        <Files size={12} style={{ color: theme.palette.text.disabled, flexShrink: 0 }} />
        <Typography variant="caption" fontWeight={600} sx={{
          flex: 1, fontSize: 10.5, color: 'text.disabled',
          textTransform: 'uppercase', letterSpacing: 0.7,
        }}>
          Documents{docs.length > 0 ? ` · ${docs.length}` : ''}
        </Typography>

        {docs.length > 0 && (
          <Tooltip title={allSelected ? 'Deselect all' : 'Select all for chat'} arrow>
            <IconButton
              size="small"
              onClick={() => { if (allSelected) setSelectedDocIds([]); else setSelectedDocIds(docs.map((d) => d.id)); }}
              aria-label={allSelected ? 'Deselect all' : 'Select all'}
              sx={{ p: 0.35, color: 'text.disabled', '&:hover': { color: 'primary.main' } }}
            >
              {allSelected ? <CheckSquare size={13} /> : <Square size={13} />}
            </IconButton>
          </Tooltip>
        )}
      </Box>

      {/* Filter files */}
      {docs.length > 0 && (
        <Box sx={{ px: 1, py: 0.5, borderBottom: `1px solid ${border}` }}>
          <Box sx={{
            display: 'flex', alignItems: 'center', gap: 0.5, px: 0.8, py: 0.3, borderRadius: '5px',
            bgcolor: isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.03)',
          }}>
            <Search size={11} style={{ color: theme.palette.text.disabled, flexShrink: 0 }} />
            <InputBase
              placeholder="Filter files…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              sx={{ fontSize: 11.5, flex: 1, color: 'text.primary', py: 0 }}
            />
            {filter && (
              <IconButton size="small" onClick={() => setFilter('')} sx={{ p: 0.1, color: 'text.disabled', '&:hover': { color: 'text.primary' } }}>
                <X size={10} />
              </IconButton>
            )}
          </Box>
        </Box>
      )}

      {docs.length === 0 ? (
        <Box sx={{ px: 2, pt: 4, textAlign: 'center' }}>
          <Box sx={{
            width: 36, height: 36, borderRadius: '10px', mx: 'auto', mb: 1.25,
            bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            border: `1px dashed ${isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)'}`,
          }}>
            <FileText size={16} style={{ color: theme.palette.text.disabled }} />
          </Box>
          <Typography variant="caption" color="text.disabled" sx={{ display: 'block', fontSize: 11, mb: 0.25 }}>
            No indexed documents
          </Typography>
          <Typography variant="caption" color="text.disabled" sx={{ display: 'block', fontSize: 10 }}>
            Upload documents to get started
          </Typography>
        </Box>
      ) : (
        <Box sx={{ pt: 0.25 }}>

          {/* Selected count pill */}
          {selectedDocIds.length > 0 && (
            <Box sx={{
              mx: 1.5, mb: 0.5, px: 1, py: 0.4, borderRadius: 1.5,
              bgcolor: alpha(theme.palette.primary.main, 0.08),
              border: `1px solid ${alpha(theme.palette.primary.main, 0.2)}`,
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            }}>
              <Typography variant="caption" sx={{ fontSize: 10.5, color: 'primary.main', fontWeight: 600 }}>
                {selectedDocIds.length} doc{selectedDocIds.length !== 1 ? 's' : ''} selected for chat
              </Typography>
              <Box
                role="button" tabIndex={0}
                onClick={() => setSelectedDocIds([])}
                onKeyDown={(e) => { if (e.key === 'Enter') setSelectedDocIds([]); }}
                sx={{ fontSize: 10, color: 'primary.main', cursor: 'pointer', opacity: 0.7, '&:hover': { opacity: 1 }, ml: 0.5 }}
              >
                ×
              </Box>
            </Box>
          )}

          {shown.length === 0 && q && (
            <Typography sx={{ px: 1.5, py: 2, fontSize: 11.5, color: 'text.disabled', fontStyle: 'italic' }}>
              No files match “{filter}”
            </Typography>
          )}

          {shown.map((doc) => {
            const isActive = doc.id === activeDocId;
            const isChecked = selectedDocIds.includes(doc.id);
            const fileInfo = getFileInfo(doc.mime_type);
            const FileIcon = fileInfo.icon;

            return (
              <Box
                key={doc.id}
                role="treeitem"
                aria-selected={isActive}
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') onSelect(doc); }}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.6,
                  px: 1, py: 0.45, cursor: 'pointer', borderRadius: '4px', mx: 0.5, mb: 0.25,
                  borderLeft: `2px solid ${isActive ? fileInfo.color : 'transparent'}`,
                  bgcolor: isActive
                    ? alpha(fileInfo.color, isDark ? 0.1 : 0.07)
                    : 'transparent',
                  transition: 'all 0.1s ease',
                  outline: 'none',
                  '&:hover': {
                    bgcolor: isActive
                      ? alpha(fileInfo.color, isDark ? 0.14 : 0.09)
                      : isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.03)',
                  },
                  '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
                }}
              >
                {/* Checkbox */}
                <Checkbox
                  size="small"
                  checked={isChecked}
                  onChange={() => toggleDocSelection(doc.id)}
                  onClick={(e) => e.stopPropagation()}
                  aria-label={`Select ${doc.name} for chat`}
                  sx={{
                    p: 0.15, flexShrink: 0,
                    color: isDark ? 'rgba(255,255,255,0.2)' : 'rgba(0,0,0,0.2)',
                    '&.Mui-checked': { color: fileInfo.color },
                    '& .MuiSvgIcon-root': { fontSize: 13 },
                  }}
                />

                {/* Inline File Icon + Name */}
                <Box
                  onClick={() => onSelect(doc)}
                  sx={{ display: 'flex', alignItems: 'center', gap: 0.6, flex: 1, minWidth: 0 }}
                >
                  <FileIcon sx={{ fontSize: 14, color: fileInfo.color, flexShrink: 0 }} />

                  <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Typography noWrap sx={{
                      fontSize: 11.5, fontWeight: isActive ? 600 : 450,
                      color: isActive ? 'text.primary' : 'text.secondary', lineHeight: 1.2,
                    }}>
                      {doc.name}
                    </Typography>
                    <Typography noWrap sx={{ fontSize: 9.5, color: 'text.disabled' }}>
                      {fileInfo.label} · {formatFileSize(doc.file_size)}
                      {doc.page_count ? ` · ${doc.page_count}p` : ''}
                    </Typography>
                  </Box>
                </Box>
              </Box>
            );
          })}
        </Box>
      )}
    </Box>
  );
}

/* ── Chats section label (module-level so it isn't recreated each render) ─────── */
function SectionLabel({ label }: { label: string }) {
  return (
    <Typography sx={{
      px: 1.5, pt: 1, pb: 0.5, fontSize: 10, fontWeight: 700,
      color: 'text.disabled', textTransform: 'uppercase', letterSpacing: 0.7, display: 'block',
    }}>
      {label}
    </Typography>
  );
}

/* ── Chats Tab ─────────────────────────────────────────────────────────────── */
function ChatsList({ activeChatId, onSelect }: { activeChatId: string | null; onSelect: (id: string | null) => void }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const activeDocument = useWorkspaceStore((s) => s.activeDocument);
  const selectedDocIds = useWorkspaceStore((s) => s.selectedDocIds);

  const { data } = useChatSessions();
  const createSession = useCreateSession();
  const deleteSession = useDeleteSession();
  const sessions = data?.sessions ?? [];

  const activeDocId = activeDocument?.id;
  const docSessions = activeDocId
    ? sessions.filter((s) => s.document_ids?.includes(activeDocId) || s.document_id === activeDocId)
    : [];
  const otherSessions = activeDocId
    ? sessions.filter((s) => !s.document_ids?.includes(activeDocId) && s.document_id !== activeDocId)
    : sessions;

  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  const handleNew = () => {
    const docIds = selectedDocIds.length > 0
      ? selectedDocIds
      : activeDocument ? [activeDocument.id] : undefined;
    createSession.mutate({
      title: activeDocument?.name ?? 'New Chat',
      document_ids: docIds,
    }, { onSuccess: (session) => onSelect(session.id) });
  };

  return (
    <Box sx={{ py: 0.5 }}>
      {/* New chat button */}
      <Box sx={{ px: 1.5, pt: 1, pb: 0.75, borderBottom: `1px solid ${border}` }}>
        <Box
          role="button" tabIndex={0}
          onClick={handleNew}
          onKeyDown={(e) => { if (e.key === 'Enter') handleNew(); }}
          sx={{
            display: 'flex', alignItems: 'center', gap: 0.75,
            px: 1.25, py: 0.7, borderRadius: '8px', cursor: 'pointer',
            border: `1px dashed ${alpha(theme.palette.primary.main, 0.35)}`,
            color: 'primary.main',
            transition: 'all 0.15s',
            outline: 'none',
            '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.06), borderStyle: 'solid' },
            '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
          }}
        >
          {createSession.isPending
            ? <CircularProgress size={12} />
            : <Plus size={13} />
          }
          <Typography variant="caption" fontWeight={600} sx={{ fontSize: 12 }}>
            New Chat
          </Typography>
        </Box>
      </Box>

      {sessions.length === 0 ? (
        <Box sx={{ px: 2, pt: 4, textAlign: 'center' }}>
          <Box sx={{
            width: 40, height: 40, borderRadius: '12px', mx: 'auto', mb: 1.5,
            bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            border: `1px dashed ${isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)'}`,
          }}>
            <MessageSquare size={18} style={{ color: theme.palette.text.disabled }} />
          </Box>
          <Typography variant="caption" color="text.disabled" sx={{ display: 'block', fontSize: 11.5 }}>
            No chats yet
          </Typography>
        </Box>
      ) : (
        <>
          {activeDocId && docSessions.length > 0 && (
            <>
              <SectionLabel label="This Document" />
              {docSessions.map((session) => (
                <ChatSessionRow
                  key={session.id} session={session}
                  isActive={session.id === activeChatId}
                  onSelect={() => onSelect(session.id)}
                  onDelete={() => deleteSession.mutate(session.id)}
                />
              ))}
            </>
          )}
          {otherSessions.length > 0 && (
            <>
              <SectionLabel label={activeDocId ? 'Other Chats' : 'All Chats'} />
              {otherSessions.map((session) => (
                <ChatSessionRow
                  key={session.id} session={session}
                  isActive={session.id === activeChatId}
                  onSelect={() => onSelect(session.id)}
                  onDelete={() => deleteSession.mutate(session.id)}
                />
              ))}
            </>
          )}
        </>
      )}
    </Box>
  );
}

/* ── Chat Session Row ─────────────────────────────────────────────────────── */
function ChatSessionRow({ session, isActive, onSelect, onDelete }: {
  session: { id: string; title: string; updated_at: string };
  isActive: boolean; onSelect: () => void; onDelete: () => void;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const [hovered, setHovered] = useState(false);

  return (
    <Box
      role="treeitem"
      aria-selected={isActive}
      tabIndex={0}
      onClick={onSelect}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onKeyDown={(e) => { if (e.key === 'Enter') onSelect(); }}
      sx={{
        display: 'flex', alignItems: 'center', gap: 0.75,
        px: 1.5, py: 0.8, cursor: 'pointer',
        borderLeft: `2px solid ${isActive ? theme.palette.primary.main : 'transparent'}`,
        bgcolor: isActive
          ? alpha(theme.palette.primary.main, isDark ? 0.08 : 0.06)
          : hovered ? alpha(theme.palette.text.primary, isDark ? 0.03 : 0.02) : 'transparent',
        transition: 'all 0.12s',
        outline: 'none',
        '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}`, outlineOffset: -2 },
      }}
    >
      <MessageSquare size={12} style={{ color: isActive ? theme.palette.primary.main : theme.palette.text.disabled, flexShrink: 0 }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography noWrap sx={{ fontSize: 12.5, fontWeight: isActive ? 600 : 450, color: isActive ? 'text.primary' : 'text.secondary' }}>
          {session.title}
        </Typography>
        <Typography sx={{ fontSize: 10, color: 'text.disabled' }}>
          {formatDate(session.updated_at)}
        </Typography>
      </Box>
      {hovered && (
        <Tooltip title="Delete chat" arrow>
          <IconButton
            size="small"
            onClick={(e) => { e.stopPropagation(); if (confirm('Delete this chat?')) onDelete(); }}
            sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'error.main' }, flexShrink: 0 }}
          >
            <Trash2 size={12} />
          </IconButton>
        </Tooltip>
      )}
    </Box>
  );
}

/* ── Main Sidebar ─────────────────────────────────────────────────────────── */
export default function WorkspaceSidebar() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const sidebarTab = useWorkspaceStore((s) => s.sidebarTab);
  const setSidebarTab = useWorkspaceStore((s) => s.setSidebarTab);
  const activeDocument = useWorkspaceStore((s) => s.activeDocument);
  const openDocument = useWorkspaceStore((s) => s.openDocument);
  const setActiveDocument = useWorkspaceStore((s) => s.setActiveDocument);

  const handleDocSelect = useCallback((doc: DocumentMetadata | null) => {
    if (doc) {
      openDocument(doc);
    } else {
      setActiveDocument(null); // "All Documents" mode
    }
  }, [openDocument, setActiveDocument]);

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  const border = isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)';

  const TABS: Array<{ value: SidebarTab; icon: React.ReactNode; label: string }> = [
    { value: 'documents', icon: <Files size={13} />, label: 'Explorer' },
    { value: 'chats', icon: <MessageSquare size={13} />, label: 'Chats' },
  ];

  return (
    <Box
      role="navigation"
      aria-label="Workspace sidebar"
      sx={{
        height: '100%', display: 'flex', flexDirection: 'column',
        bgcolor: isDark ? '#161B22' : '#F6F8FA',
        borderRight: `1px solid ${border}`,
        overflow: 'hidden',
      }}
    >
      {/* ── Tab Header ── */}
      <Box sx={{
        px: 1, py: 0.6, display: 'flex', alignItems: 'center', gap: 0.25, flexShrink: 0,
        borderBottom: `1px solid ${border}`,
      }}>
        {/* Segmented control */}
        <Box sx={{
          display: 'flex', alignItems: 'center', gap: 0.25, flex: 1,
          p: 0.4, borderRadius: 1.5,
          bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.05)',
          border: `1px solid ${border}`,
        }}>
          {TABS.map(({ value, icon, label }) => {
            const isActive = sidebarTab === value;
            return (
              <Box
                key={value}
                role="tab"
                aria-selected={isActive}
                tabIndex={0}
                onClick={() => setSidebarTab(value)}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setSidebarTab(value); }}
                sx={{
                  flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 0.5,
                  px: 0.75, py: 0.45, borderRadius: 1, cursor: 'pointer',
                  bgcolor: isActive ? isDark ? 'rgba(255,255,255,0.1)' : '#FFFFFF' : 'transparent',
                  boxShadow: isActive ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
                  color: isActive ? 'text.primary' : 'text.disabled',
                  transition: 'all 0.15s',
                  outline: 'none',
                  '&:hover': { color: 'text.primary' },
                  '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}` },
                }}
              >
                {icon}
                <Typography variant="caption" fontWeight={isActive ? 600 : 500} sx={{ fontSize: 11 }}>
                  {label}
                </Typography>
              </Box>
            );
          })}
        </Box>
      </Box>

      {/* ── Tab Content ── */}
      <Box
        role="tabpanel"
        sx={{
          flex: 1, overflowY: 'auto', minHeight: 0,
          '&::-webkit-scrollbar': { width: 4 },
          '&::-webkit-scrollbar-track': { background: 'transparent' },
          '&::-webkit-scrollbar-thumb': { background: isDark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)', borderRadius: 2 },
          '&::-webkit-scrollbar-thumb:hover': { background: isDark ? 'rgba(255,255,255,0.18)' : 'rgba(0,0,0,0.18)' },
        }}
      >
        {sidebarTab === 'documents' ? (
          <DocumentsList activeDocId={activeDocument?.id ?? null} onSelect={handleDocSelect} />
        ) : (
          <ChatsList activeChatId={activeChatId} onSelect={setActiveChatId} />
        )}
      </Box>
    </Box>
  );
}
