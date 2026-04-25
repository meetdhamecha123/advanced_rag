import { useState } from 'react';
import {
  Drawer,
  Box,
  Typography,
  alpha,
  IconButton,
  Button,
  Tooltip,
  Collapse,
  Badge,
} from '@mui/material';
import {
  Dashboard as DashboardIcon,
  Description as DocsIcon,
  Chat as ChatIcon,
  Settings as SettingsIcon,
  AutoAwesome as LogoIcon,
  Close as CloseIcon,
  Add,
  KeyboardArrowRight,
  ChatBubbleOutlined as TinyChatIcon,
  LibraryBooks as ContextIcon,
  History as HistoryIcon,
  FolderOpen as ViewerIcon,
} from '@mui/icons-material';
import { useNavigate, useLocation } from 'react-router-dom';
import { useUIStore } from '@/stores/useUIStore';
import { useTheme } from '@mui/material/styles';
import { useChatSessions, useCreateSession, useDeleteSession } from '@/hooks/useChatSessions';
import { useDocuments } from '@/hooks/useDocuments';

interface Props {
  width: number;
  isMobile: boolean;
}

const NAV_ITEMS = [
  { path: '/',          label: 'Dashboard', icon: DashboardIcon },
  { path: '/chat',      label: 'Chat',      icon: ChatIcon       },
  { path: '/documents', label: 'Documents', icon: DocsIcon       },
  { path: '/viewer',    label: 'Viewer',    icon: ViewerIcon     },
  { path: '/settings',  label: 'Settings',  icon: SettingsIcon   },
];

function SectionLabel({
  title,
  icon: Icon,
  open,
  onToggle,
  badge,
}: {
  title: string;
  icon: React.ElementType;
  open: boolean;
  onToggle: () => void;
  badge?: number;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  return (
    <Box
      onClick={onToggle}
      sx={{
        display: 'flex',
        alignItems: 'center',
        px: 1.5,
        py: 0.6,
        mx: 0.5,
        mt: 1,
        mb: 0.25,
        borderRadius: '4px',
        cursor: 'pointer',
        userSelect: 'none',
        gap: 0.75,
        color: theme.palette.text.disabled,
        transition: 'color 0.15s, background 0.15s',
        '&:hover': {
          color: theme.palette.text.secondary,
          bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
        },
      }}
    >
      <KeyboardArrowRight
        sx={{
          fontSize: 13,
          transform: open ? 'rotate(90deg)' : 'none',
          transition: 'transform 0.18s cubic-bezier(0.4,0,0.2,1)',
          flexShrink: 0,
        }}
      />
      <Icon sx={{ fontSize: 13, flexShrink: 0 }} />
      <Typography
        sx={{
          fontWeight: 600,
          fontSize: '0.65rem',
          letterSpacing: '0.07em',
          textTransform: 'uppercase',
          flexGrow: 1,
        }}
      >
        {title}
      </Typography>
      {badge !== undefined && badge > 0 && (
        <Box
          sx={{
            fontSize: '0.6rem',
            fontWeight: 700,
            px: 0.75,
            height: 16,
            display: 'flex',
            alignItems: 'center',
            borderRadius: '8px',
            bgcolor: alpha(theme.palette.primary.main, 0.15),
            color: theme.palette.primary.main,
          }}
        >
          {badge}
        </Box>
      )}
    </Box>
  );
}

export default function Sidebar({ width, isMobile }: Props) {
  const navigate = useNavigate();
  const location = useLocation();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const activeChatId = useUIStore((s) => s.activeChatId);
  const setActiveChatId = useUIStore((s) => s.setActiveChatId);
  const selectedDocIds = useUIStore((s) => s.selectedDocIds);
  const toggleDocId = useUIStore((s) => s.toggleDocId);
  const setSelectedDocIds = useUIStore((s) => s.setSelectedDocIds);

  const [historyOpen, setHistoryOpen] = useState(true);
  const [contextOpen, setContextOpen] = useState(true);

  const { data: sessionsData } = useChatSessions();
  const { data: docsData } = useDocuments(1, 100, 'indexed');
  const createSession = useCreateSession();
  const deleteSession = useDeleteSession();

  const sessions = sessionsData?.sessions ?? [];
  const indexedDocs = docsData?.documents ?? [];
  const allSelected = indexedDocs.length > 0 && indexedDocs.every((d) => selectedDocIds.includes(d.id));

  const handleNewChat = () => {
    createSession.mutate({ title: 'New Chat' }, {
      onSuccess: (session) => {
        setActiveChatId(session.id);
        navigate('/chat');
        if (isMobile) setSidebarOpen(false);
      },
    });
  };

  const handleSelectChat = (id: string) => {
    setActiveChatId(id);
    navigate('/chat');
    if (isMobile) setSidebarOpen(false);
  };

  const sidebarBg = isDark ? '#060B14' : '#F1F5F9';
  const dividerColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)';

  const drawerContent = (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>

      {/* ─── Header ─── */}
      <Box
        sx={{
          px: 2,
          pt: 2,
          pb: 1.5,
          display: 'flex',
          alignItems: 'center',
          gap: 1.25,
          borderBottom: `1px solid ${dividerColor}`,
        }}
      >
        <Box
          sx={{
            width: 26, height: 26, borderRadius: '6px', flexShrink: 0,
            background: `linear-gradient(135deg, ${theme.palette.primary.main}, ${theme.palette.secondary.main})`,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            boxShadow: `0 2px 10px ${alpha(theme.palette.primary.main, 0.4)}`,
          }}
        >
          <LogoIcon sx={{ color: '#fff', fontSize: 14 }} />
        </Box>
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          <Typography sx={{ fontWeight: 700, fontSize: '0.82rem', color: isDark ? '#F1F5F9' : '#0F172A', lineHeight: 1 }}>
            Advanced RAG
          </Typography>
          <Typography sx={{ fontSize: '0.6rem', color: theme.palette.text.disabled, mt: 0.3 }}>
            Document Intelligence
          </Typography>
        </Box>
        {isMobile && (
          <IconButton size="small" onClick={() => setSidebarOpen(false)} sx={{ color: theme.palette.text.disabled, p: 0.5 }}>
            <CloseIcon sx={{ fontSize: 14 }} />
          </IconButton>
        )}
      </Box>

      {/* ─── App Navigation ─── */}
      <Box sx={{ px: 1, pt: 1.5, pb: 1 }}>
        {NAV_ITEMS.map(({ path, label, icon: Icon }) => {
          const active = path === '/' ? location.pathname === '/' : location.pathname.startsWith(path);
          return (
            <Box
              key={path}
              onClick={() => navigate(path)}
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1.25,
                px: 1.5,
                py: 0.55,
                mb: 0.25,
                borderRadius: '6px',
                cursor: 'pointer',
                position: 'relative',
                bgcolor: active
                  ? isDark ? alpha(theme.palette.primary.main, 0.14) : alpha(theme.palette.primary.main, 0.09)
                  : 'transparent',
                transition: 'background 0.15s',
                '&:hover': {
                  bgcolor: active
                    ? isDark ? alpha(theme.palette.primary.main, 0.18) : alpha(theme.palette.primary.main, 0.12)
                    : isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)',
                },
              }}
            >
              {active && (
                <Box
                  sx={{
                    position: 'absolute',
                    left: 0,
                    top: '20%',
                    height: '60%',
                    width: 2.5,
                    borderRadius: '0 2px 2px 0',
                    bgcolor: theme.palette.primary.main,
                  }}
                />
              )}
              <Icon
                sx={{
                  fontSize: 15,
                  color: active ? theme.palette.primary.main : theme.palette.text.disabled,
                  transition: 'color 0.15s',
                }}
              />
              <Typography
                sx={{
                  fontSize: '0.8rem',
                  fontWeight: active ? 600 : 400,
                  color: active ? (isDark ? '#F1F5F9' : '#0F172A') : theme.palette.text.secondary,
                  transition: 'color 0.15s, font-weight 0.15s',
                }}
              >
                {label}
              </Typography>
            </Box>
          );
        })}
      </Box>

      {/* ─── New Chat ─── */}
      <Box sx={{ px: 1.5, pb: 1.5, borderBottom: `1px solid ${dividerColor}` }}>
        <Button
          fullWidth
          variant="contained"
          startIcon={<Add sx={{ fontSize: 14 }} />}
          onClick={handleNewChat}
          disabled={createSession.isPending}
          size="small"
          sx={{
            borderRadius: '6px',
            py: 0.65,
            fontSize: '0.75rem',
            fontWeight: 600,
            letterSpacing: '0.01em',
            boxShadow: 'none',
            bgcolor: theme.palette.primary.main,
            '&:hover': { boxShadow: `0 4px 14px ${alpha(theme.palette.primary.main, 0.4)}`, bgcolor: theme.palette.primary.dark },
          }}
        >
          {createSession.isPending ? 'Creating…' : 'New Chat'}
        </Button>
      </Box>

      {/* ─── Scrollable Sections ─── */}
      <Box sx={{ flexGrow: 1, overflowY: 'auto', overflowX: 'hidden', pb: 1 }}>

        {/* Knowledge Context */}
        <SectionLabel
          title="Knowledge Context"
          icon={ContextIcon}
          open={contextOpen}
          onToggle={() => setContextOpen((v) => !v)}
          badge={selectedDocIds.length}
        />
        <Collapse in={contextOpen} timeout={180} unmountOnExit>
          {indexedDocs.length > 0 ? (
            <>
              {/* Select All row */}
              <Box
                onClick={() => setSelectedDocIds(allSelected ? [] : indexedDocs.map((d) => d.id))}
                sx={{
                  display: 'flex', alignItems: 'center',
                  px: 2.5, py: 0.35, cursor: 'pointer',
                  '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.025)' },
                }}
              >
                {/* Checkbox */}
                <Box
                  sx={{
                    width: 12, height: 12, borderRadius: '3px', flexShrink: 0,
                    border: `1px solid ${allSelected ? theme.palette.primary.main : alpha(theme.palette.text.disabled, 0.5)}`,
                    bgcolor: allSelected ? theme.palette.primary.main : 'transparent',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    mr: 1.5, transition: 'all 0.12s',
                  }}
                >
                  {allSelected && <svg width="8" height="6" viewBox="0 0 10 8" fill="none"><path d="M1 4.5L3.5 7L9 1" stroke="white" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/></svg>}
                </Box>
                <Typography sx={{ fontSize: '0.7rem', color: theme.palette.text.disabled, fontStyle: 'italic' }}>
                  All documents
                </Typography>
              </Box>

              {indexedDocs.map((doc) => {
                const isSelected = selectedDocIds.includes(doc.id);
                return (
                  <Tooltip key={doc.id} title={doc.name} placement="right" enterDelay={600}>
                    <Box
                      onClick={() => toggleDocId(doc.id)}
                      sx={{
                        display: 'flex', alignItems: 'center',
                        px: 2.5, py: 0.4,
                        cursor: 'pointer',
                        borderLeft: isSelected ? `2px solid ${theme.palette.primary.main}` : '2px solid transparent',
                        bgcolor: isSelected ? alpha(theme.palette.primary.main, isDark ? 0.07 : 0.04) : 'transparent',
                        transition: 'background 0.12s, border-color 0.12s',
                        '&:hover': {
                          bgcolor: isSelected
                            ? alpha(theme.palette.primary.main, isDark ? 0.11 : 0.07)
                            : isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.025)',
                        },
                      }}
                    >
                      {/* Custom checkbox */}
                      <Box
                        sx={{
                          width: 12, height: 12, borderRadius: '3px', flexShrink: 0,
                          border: `1px solid ${isSelected ? theme.palette.primary.main : alpha(theme.palette.text.disabled, 0.5)}`,
                          bgcolor: isSelected ? theme.palette.primary.main : 'transparent',
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          mr: 1.5, transition: 'all 0.12s',
                        }}
                      >
                        {isSelected && <svg width="8" height="6" viewBox="0 0 10 8" fill="none"><path d="M1 4.5L3.5 7L9 1" stroke="white" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/></svg>}
                      </Box>
                      <DocsIcon
                        sx={{
                          fontSize: 11,
                          color: isSelected ? theme.palette.primary.main : theme.palette.text.disabled,
                          mr: 1, flexShrink: 0,
                        }}
                      />
                      <Typography
                        sx={{
                          fontSize: '0.72rem',
                          fontWeight: isSelected ? 500 : 400,
                          color: isSelected ? (isDark ? '#E2E8F0' : '#1E293B') : theme.palette.text.secondary,
                          overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                        }}
                      >
                        {doc.name}
                      </Typography>
                    </Box>
                  </Tooltip>
                );
              })}
            </>
          ) : (
            <Box sx={{ px: 3, py: 0.75 }}>
              <Typography sx={{ fontSize: '0.7rem', color: theme.palette.text.disabled, fontStyle: 'italic' }}>
                No indexed documents.
              </Typography>
            </Box>
          )}
        </Collapse>

        {/* Chat History */}
        <SectionLabel
          title="Chat History"
          icon={HistoryIcon}
          open={historyOpen}
          onToggle={() => setHistoryOpen((v) => !v)}
        />
        <Collapse in={historyOpen} timeout={180} unmountOnExit>
          {sessions.length > 0 ? (
            sessions.map((session) => {
              const isActive = session.id === activeChatId && location.pathname.startsWith('/chat');
              return (
                <Box
                  key={session.id}
                  onClick={() => handleSelectChat(session.id)}
                  sx={{
                    display: 'flex', alignItems: 'center',
                    px: 2.5, py: 0.4,
                    cursor: 'pointer',
                    borderLeft: isActive ? `2px solid ${theme.palette.primary.main}` : '2px solid transparent',
                    bgcolor: isActive ? alpha(theme.palette.primary.main, isDark ? 0.07 : 0.04) : 'transparent',
                    transition: 'background 0.12s',
                    '&:hover': {
                      bgcolor: isActive
                        ? alpha(theme.palette.primary.main, isDark ? 0.11 : 0.07)
                        : isDark ? 'rgba(255,255,255,0.03)' : 'rgba(0,0,0,0.025)',
                    },
                    '&:hover .delete-btn': { opacity: 0.4 },
                    '& .delete-btn:hover': { opacity: 1 },
                  }}
                >
                  <TinyChatIcon
                    sx={{ fontSize: 11, color: isActive ? theme.palette.primary.main : theme.palette.text.disabled, mr: 1.5, flexShrink: 0 }}
                  />
                  <Typography
                    sx={{
                      flexGrow: 1, fontSize: '0.72rem',
                      fontWeight: isActive ? 500 : 400,
                      color: isActive ? (isDark ? '#E2E8F0' : '#1E293B') : theme.palette.text.secondary,
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    }}
                  >
                    {session.title}
                  </Typography>
                  <IconButton
                    className="delete-btn"
                    size="small"
                    onClick={(e) => { e.stopPropagation(); if (confirm('Delete?')) deleteSession.mutate(session.id); }}
                    sx={{ opacity: 0, p: 0.25, ml: 0.5, flexShrink: 0, transition: 'opacity 0.15s', color: theme.palette.text.disabled, '&:hover': { color: theme.palette.error.main } }}
                  >
                    <CloseIcon sx={{ fontSize: 11 }} />
                  </IconButton>
                </Box>
              );
            })
          ) : (
            <Box sx={{ px: 3, py: 0.75 }}>
              <Typography sx={{ fontSize: '0.7rem', color: theme.palette.text.disabled, fontStyle: 'italic' }}>
                No prior chats.
              </Typography>
            </Box>
          )}
        </Collapse>

      </Box>

      {/* ─── Footer ─── */}
      <Box
        sx={{
          px: 2, py: 1.25,
          borderTop: `1px solid ${dividerColor}`,
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        }}
      >
        <Typography sx={{ fontSize: '0.6rem', color: theme.palette.text.disabled }}>
          v1.0.0 · Qdrant + Gemini
        </Typography>
        {selectedDocIds.length > 0 && (
          <Box
            sx={{
              px: 1, py: 0.25, borderRadius: '4px',
              bgcolor: alpha(theme.palette.primary.main, 0.12),
              display: 'flex', alignItems: 'center', gap: 0.5,
            }}
          >
            <Box sx={{ width: 5, height: 5, borderRadius: '50%', bgcolor: theme.palette.primary.main }} />
            <Typography sx={{ fontSize: '0.6rem', fontWeight: 600, color: theme.palette.primary.main }}>
              {selectedDocIds.length} active
            </Typography>
          </Box>
        )}
      </Box>

    </Box>
  );

  const paperSx = {
    width,
    boxSizing: 'border-box',
    display: 'flex',
    flexDirection: 'column',
    bgcolor: sidebarBg,
    borderRight: `1px solid ${dividerColor}`,
  };

  if (isMobile) {
    return (
      <Drawer variant="temporary" open={sidebarOpen} onClose={() => setSidebarOpen(false)} ModalProps={{ keepMounted: true }}
        sx={{ '& .MuiDrawer-paper': paperSx }}>
        {drawerContent}
      </Drawer>
    );
  }

  return (
    <Drawer variant="persistent" open={sidebarOpen}
      sx={{
        width: sidebarOpen ? width : 0, flexShrink: 0,
        '& .MuiDrawer-paper': { ...paperSx, transition: 'width 0.28s cubic-bezier(0.4,0,0.2,1)' },
      }}
    >
      {drawerContent}
    </Drawer>
  );
}
