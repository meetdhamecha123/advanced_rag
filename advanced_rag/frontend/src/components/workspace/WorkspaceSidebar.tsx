/**
 * WorkspaceSidebar — VS Code-style left panel with Documents + Chats tabs.
 * Documents have bigger items with file type icons and multi-select checkboxes.
 */

import {
  Box, Typography, Button, IconButton, Tabs, Tab,
  Checkbox, Chip, alpha, Tooltip,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Add,
  Close as CloseIcon,
  ChatBubbleOutlineRounded as ChatIcon,
  Circle,
  SelectAll,
  Deselect,
  PictureAsPdf,
  Description,
  TextSnippet,
  Image as ImageIcon,
  TableChart,
  InsertDriveFile,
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

export default function WorkspaceSidebar() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const sidebarTab = useWorkspaceStore((s) => s.sidebarTab);
  const setSidebarTab = useWorkspaceStore((s) => s.setSidebarTab);
  const activeDocument = useWorkspaceStore((s) => s.activeDocument);
  const openDocument = useWorkspaceStore((s) => s.openDocument);
  const selectedDocIds = useWorkspaceStore((s) => s.selectedDocIds);

  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);

  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  return (
    <Box
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        bgcolor: isDark ? alpha('#0D1117', 0.92) : alpha('#F5F7FA', 0.95),
        backdropFilter: 'blur(16px)',
        borderRight: `1px solid ${border}`,
        overflow: 'hidden',
      }}
    >
      {/* Tabs */}
      <Tabs
        value={sidebarTab}
        onChange={(_, v) => setSidebarTab(v as SidebarTab)}
        variant="fullWidth"
        sx={{
          minHeight: 36,
          borderBottom: `1px solid ${border}`,
          '& .MuiTab-root': {
            minHeight: 36,
            fontSize: '0.72rem',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            py: 0,
          },
          '& .MuiTabs-indicator': { height: 2 },
        }}
      >
        <Tab
          icon={<InsertDriveFile sx={{ fontSize: 15 }} />}
          iconPosition="start"
          label="Explorer"
          value="documents"
        />
        <Tab
          icon={<ChatIcon sx={{ fontSize: 15 }} />}
          iconPosition="start"
          label="Chats"
          value="chats"
        />
      </Tabs>

      {/* Selected docs count badge */}
      {sidebarTab === 'documents' && selectedDocIds.length > 0 && (
        <Box sx={{
          px: 1.25, py: 0.5,
          borderBottom: `1px solid ${border}`,
          bgcolor: alpha(theme.palette.primary.main, isDark ? 0.06 : 0.04),
          display: 'flex', alignItems: 'center', gap: 0.5,
        }}>
          <Chip
            size="small"
            label={`${selectedDocIds.length} doc${selectedDocIds.length !== 1 ? 's' : ''} selected for chat`}
            sx={{
              height: 20, fontSize: '0.62rem', fontWeight: 600,
              bgcolor: alpha(theme.palette.primary.main, 0.12),
              color: theme.palette.primary.main,
            }}
          />
        </Box>
      )}

      {/* Tab Content */}
      <Box sx={{ flex: 1, overflow: 'auto',
        '&::-webkit-scrollbar': { width: 4 },
        '&::-webkit-scrollbar-thumb': { bgcolor: isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)', borderRadius: 2 },
      }}>
        {sidebarTab === 'documents' ? (
          <DocumentsList
            activeDocId={activeDocument?.id ?? null}
            onSelect={openDocument}
          />
        ) : (
          <ChatsList
            activeChatId={activeChatId}
            onSelect={setActiveChatId}
          />
        )}
      </Box>
    </Box>
  );
}

/* ── Documents Tab ────────────────────────────────────────────────────────── */
function DocumentsList({
  activeDocId,
  onSelect,
}: {
  activeDocId: string | null;
  onSelect: (doc: DocumentMetadata) => void;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { data } = useDocuments(1, 100, 'indexed');
  const docs = data?.documents ?? [];

  const selectedDocIds = useWorkspaceStore((s) => s.selectedDocIds);
  const toggleDocSelection = useWorkspaceStore((s) => s.toggleDocSelection);
  const setSelectedDocIds = useWorkspaceStore((s) => s.setSelectedDocIds);

  if (docs.length === 0) {
    return (
      <Box sx={{ py: 6, textAlign: 'center' }}>
        <InsertDriveFile sx={{ fontSize: 36, color: 'text.disabled', mb: 1 }} />
        <Typography sx={{ fontSize: '0.78rem', color: 'text.disabled' }}>
          No indexed documents
        </Typography>
        <Typography sx={{ fontSize: '0.65rem', color: 'text.disabled', mt: 0.5 }}>
          Upload documents to get started
        </Typography>
      </Box>
    );
  }

  const allSelected = docs.length > 0 && docs.every((d) => selectedDocIds.includes(d.id));

  return (
    <Box sx={{ py: 0.75 }}>
      {/* Section header */}
      <Box sx={{ display: 'flex', alignItems: 'center', px: 1.25, py: 0.5, mb: 0.25 }}>
        <Typography
          sx={{
            flex: 1, fontSize: '0.62rem', fontWeight: 700,
            color: theme.palette.primary.main, letterSpacing: '0.06em',
            textTransform: 'uppercase',
          }}
        >
          Documents · {docs.length}
        </Typography>
        <Tooltip title={allSelected ? 'Deselect all' : 'Select all for chat'}>
          <IconButton
            size="small"
            onClick={() => {
              if (allSelected) setSelectedDocIds([]);
              else setSelectedDocIds(docs.map((d) => d.id));
            }}
            sx={{ p: 0.3, color: 'text.disabled', '&:hover': { color: 'primary.main' } }}
          >
            {allSelected
              ? <Deselect sx={{ fontSize: 14 }} />
              : <SelectAll sx={{ fontSize: 14 }} />
            }
          </IconButton>
        </Tooltip>
      </Box>

      {/* Document items */}
      {docs.map((doc) => {
        const isActive = doc.id === activeDocId;
        const isChecked = selectedDocIds.includes(doc.id);
        const fileInfo = getFileInfo(doc.mime_type);
        const FileIcon = fileInfo.icon;

        return (
          <Box
            key={doc.id}
            sx={{
              display: 'flex', alignItems: 'center', gap: 0.5,
              px: 0.75, py: 0.5, mx: 0.75, mb: 0.5,
              borderRadius: '8px',
              bgcolor: isActive
                ? alpha(theme.palette.primary.main, isDark ? 0.14 : 0.08)
                : 'transparent',
              borderLeft: isActive
                ? `3px solid ${theme.palette.primary.main}`
                : '3px solid transparent',
              transition: 'all 0.15s ease',
              cursor: 'pointer',
              '&:hover': {
                bgcolor: isActive
                  ? alpha(theme.palette.primary.main, isDark ? 0.16 : 0.10)
                  : isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
              },
            }}
          >
            {/* Checkbox */}
            <Checkbox
              size="small"
              checked={isChecked}
              onChange={() => toggleDocSelection(doc.id)}
              onClick={(e) => e.stopPropagation()}
              sx={{
                p: 0.3,
                '& .MuiSvgIcon-root': { fontSize: 16 },
                color: 'text.disabled',
                '&.Mui-checked': { color: theme.palette.primary.main },
              }}
            />

            {/* File icon + name (click to open) */}
            <Box
              onClick={() => onSelect(doc)}
              sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flex: 1, minWidth: 0 }}
            >
              {/* File type icon */}
              <Box
                sx={{
                  width: 30, height: 30, borderRadius: '6px', flexShrink: 0,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  bgcolor: alpha(fileInfo.color, isDark ? 0.12 : 0.08),
                }}
              >
                <FileIcon sx={{ fontSize: 16, color: fileInfo.color }} />
              </Box>

              {/* Name + meta */}
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  sx={{
                    fontSize: '0.76rem',
                    fontWeight: isActive ? 600 : 500,
                    color: isActive ? theme.palette.text.primary : theme.palette.text.secondary,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    lineHeight: 1.3,
                  }}
                >
                  {doc.name}
                </Typography>
                <Typography
                  sx={{
                    fontSize: '0.58rem', color: 'text.disabled',
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  }}
                >
                  {fileInfo.label} · {formatFileSize(doc.file_size)}
                  {doc.page_count ? ` · ${doc.page_count}p` : ''}
                </Typography>
              </Box>

              {/* Status dot */}
              <Circle sx={{ fontSize: 7, color: '#10B981', flexShrink: 0 }} />
            </Box>
          </Box>
        );
      })}
    </Box>
  );
}

/* ── Chats Tab ────────────────────────────────────────────────────────────── */
function ChatsList({
  activeChatId,
  onSelect,
}: {
  activeChatId: string | null;
  onSelect: (id: string | null) => void;
}) {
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
    ? sessions.filter((s) =>
        s.document_ids?.includes(activeDocId) || s.document_id === activeDocId
      )
    : [];
  const otherSessions = activeDocId
    ? sessions.filter((s) =>
        !s.document_ids?.includes(activeDocId) && s.document_id !== activeDocId
      )
    : sessions;

  const handleNew = () => {
    const docIds = selectedDocIds.length > 0
      ? selectedDocIds
      : activeDocument
        ? [activeDocument.id]
        : undefined;
    createSession.mutate({
      title: activeDocument?.name ?? 'New Chat',
      document_ids: docIds,
    }, {
      onSuccess: (session) => onSelect(session.id),
    });
  };

  const border = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)';

  return (
    <Box sx={{ py: 0.75 }}>
      <Box sx={{ px: 1, mb: 0.75 }}>
        <Button
          fullWidth variant="contained" size="small"
          startIcon={<Add sx={{ fontSize: 14 }} />}
          onClick={handleNew}
          disabled={createSession.isPending}
          sx={{
            borderRadius: '8px', py: 0.6, fontSize: '0.72rem', fontWeight: 600,
            boxShadow: 'none',
            '&:hover': { boxShadow: `0 4px 14px ${alpha(theme.palette.primary.main, 0.3)}` },
          }}
        >
          New Chat
        </Button>
      </Box>

      {/* Document-specific sessions */}
      {activeDocId && docSessions.length > 0 && (
        <>
          <Typography sx={{ px: 1.5, py: 0.4, fontSize: '0.58rem', fontWeight: 700, color: theme.palette.primary.main, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
            This Document
          </Typography>
          {docSessions.map((session) => (
            <ChatSessionRow
              key={session.id}
              session={session}
              isActive={session.id === activeChatId}
              onSelect={() => onSelect(session.id)}
              onDelete={() => deleteSession.mutate(session.id)}
            />
          ))}
        </>
      )}

      {/* Other sessions */}
      {otherSessions.length > 0 && (
        <>
          {activeDocId && docSessions.length > 0 && (
            <Box sx={{ mx: 1, my: 0.5, borderTop: `1px solid ${border}` }} />
          )}
          <Typography sx={{ px: 1.5, py: 0.4, fontSize: '0.58rem', fontWeight: 700, color: 'text.disabled', letterSpacing: '0.05em', textTransform: 'uppercase' }}>
            {activeDocId ? 'Other Chats' : 'All Chats'}
          </Typography>
          {otherSessions.map((session) => (
            <ChatSessionRow
              key={session.id}
              session={session}
              isActive={session.id === activeChatId}
              onSelect={() => onSelect(session.id)}
              onDelete={() => deleteSession.mutate(session.id)}
            />
          ))}
        </>
      )}

      {sessions.length === 0 && (
        <Box sx={{ py: 4, textAlign: 'center' }}>
          <ChatIcon sx={{ fontSize: 28, color: 'text.disabled', mb: 0.5 }} />
          <Typography sx={{ fontSize: '0.72rem', color: 'text.disabled' }}>
            No chats yet
          </Typography>
        </Box>
      )}
    </Box>
  );
}

/* ── Single Chat Session Row ──────────────────────────────────────────────── */
function ChatSessionRow({
  session,
  isActive,
  onSelect,
  onDelete,
}: {
  session: { id: string; title: string; updated_at: string };
  isActive: boolean;
  onSelect: () => void;
  onDelete: () => void;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      onClick={onSelect}
      sx={{
        display: 'flex', alignItems: 'center', gap: 1,
        px: 1.25, py: 0.6, mx: 0.75, mb: 0.25,
        borderRadius: '8px', cursor: 'pointer',
        bgcolor: isActive
          ? alpha(theme.palette.primary.main, isDark ? 0.12 : 0.07)
          : 'transparent',
        borderLeft: isActive
          ? `3px solid ${theme.palette.primary.main}`
          : '3px solid transparent',
        transition: 'all 0.12s',
        '&:hover': {
          bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
        },
        '&:hover .delete-btn': { opacity: 0.5 },
      }}
    >
      <ChatIcon sx={{ fontSize: 13, color: isActive ? theme.palette.primary.main : 'text.disabled', flexShrink: 0 }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{
          fontSize: '0.74rem', fontWeight: isActive ? 600 : 400,
          color: isActive ? theme.palette.text.primary : theme.palette.text.secondary,
          overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
        }}>
          {session.title}
        </Typography>
        <Typography sx={{ fontSize: '0.58rem', color: 'text.disabled' }}>
          {formatDate(session.updated_at)}
        </Typography>
      </Box>
      <IconButton
        className="delete-btn" size="small"
        onClick={(e) => { e.stopPropagation(); if (confirm('Delete?')) onDelete(); }}
        sx={{ opacity: 0, p: 0.25, flexShrink: 0, transition: 'opacity 0.15s', color: 'text.disabled', '&:hover': { opacity: 1, color: 'error.main' } }}
      >
        <CloseIcon sx={{ fontSize: 12 }} />
      </IconButton>
    </Box>
  );
}
