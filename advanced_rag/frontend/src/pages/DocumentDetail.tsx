import { useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  Box,
  Typography,
  Chip,
  Button,
  CircularProgress,
  alpha,
  Tooltip,
  Dialog,
  DialogContent,
  IconButton,
} from '@mui/material';
import {
  ArrowBack,
  Download,
  Delete,
  Replay,
  CheckCircleOutlined,
  ErrorOutlined,
  HourglassEmptyOutlined,
  SyncOutlined,
  OpenInFull,
  Close as CloseIcon,
  FolderOpen,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import LoadingSkeleton from '@/components/common/LoadingSkeleton';
import { documentsApi } from '@/api/documents';
import { getMimeInfo } from '@/utils/mimeIcons';
import { formatFileSize, formatDate } from '@/utils/formatters';
import { useTheme, type Theme } from '@mui/material/styles';
import { useDocumentAnalytics } from '@/hooks/useAnalytics';
import DocumentViewer from '@/components/viewer/DocumentViewer';

const STATUS_CONFIG: Record<string, { color: string; icon: typeof CheckCircleOutlined; label: string }> = {
  indexed:    { color: '#10B981', icon: CheckCircleOutlined, label: 'Indexed' },
  processing: { color: '#3B82F6', icon: SyncOutlined,        label: 'Processing' },
  pending:    { color: '#F59E0B', icon: HourglassEmptyOutlined, label: 'Pending' },
  failed:     { color: '#EF4444', icon: ErrorOutlined,       label: 'Failed' },
};

// ── Reusable page renderer (used in both normal and fullscreen views) ──────────
function PageList({
  pages,
  isDark,
  dividerColor,
  theme,
}: {
  pages: { page_number: number; word_count?: number; content: string }[];
  isDark: boolean;
  dividerColor: string;
  theme: Theme;
}) {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      {pages.map((p, i) => (
        <Box key={i}>
          {/* Page divider label */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
            <Box sx={{ height: 1, flex: 1, bgcolor: dividerColor }} />
            <Typography
              sx={{
                fontSize: '0.62rem', fontWeight: 700,
                color: theme.palette.text.disabled,
                textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap',
              }}
            >
              Page {p.page_number}{p.word_count ? ` · ${p.word_count} words` : ''}
            </Typography>
            <Box sx={{ height: 1, flex: 1, bgcolor: dividerColor }} />
          </Box>

          {/* Page content */}
          <Box
            sx={{
              p: 2.5,
              borderRadius: '6px',
              border: `1px solid ${dividerColor}`,
              bgcolor: isDark ? alpha('#000', 0.15) : alpha(theme.palette.primary.main, 0.015),
              fontFamily: '"Inter", sans-serif',
              fontSize: '0.84rem',
              lineHeight: 1.9,
              color: isDark ? '#CBD5E1' : '#334155',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
            }}
          >
            {p.content}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

// ── Usage Analytics sub-component ─────────────────────────────────────────────
function UsageAnalytics({
  documentId,
  theme,
  isDark,
  dividerColor,
}: {
  documentId: string;
  theme: Theme;
  isDark: boolean;
  dividerColor: string;
}) {
  const { data: analytics, isLoading } = useDocumentAnalytics(documentId);

  if (isLoading) return <LoadingSkeleton rows={1} height={48} />;
  if (!analytics) return null;

  const items = [
    { label: 'Chat Sessions', value: analytics.chat_sessions_using },
    { label: 'Total Queries', value: analytics.total_queries },
  ];

  return (
    <Box sx={{ mb: 3 }}>
      <Typography sx={{ fontSize: '0.72rem', fontWeight: 700, color: theme.palette.text.disabled, textTransform: 'uppercase', letterSpacing: '0.07em', mb: 1 }}>
        Usage Analytics
      </Typography>
      <Box sx={{ display: 'flex', gap: 1.5 }}>
        {items.map((item) => (
          <Box
            key={item.label}
            sx={{
              flex: 1,
              px: 2, py: 1.5,
              borderRadius: '8px',
              border: `1px solid ${dividerColor}`,
              bgcolor: isDark ? alpha('#fff', 0.02) : alpha('#000', 0.01),
            }}
          >
            <Typography sx={{ fontSize: '0.6rem', fontWeight: 600, color: theme.palette.text.disabled, textTransform: 'uppercase', letterSpacing: '0.07em', mb: 0.5 }}>
              {item.label}
            </Typography>
            <Typography sx={{ fontSize: '1.1rem', fontWeight: 700, color: theme.palette.text.primary }}>
              {item.value}
            </Typography>
          </Box>
        ))}
      </Box>
    </Box>
  );
}

export default function DocumentDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const [fullscreen, setFullscreen] = useState(false);

  const { data: doc, isLoading } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id!),
    enabled: !!id,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === 'processing' || status === 'pending') return 2000;
      return false;
    },
  });

  const { data: preview, isLoading: previewLoading } = useQuery({
    queryKey: ['document', id, 'preview'],
    queryFn: () => documentsApi.preview(id!),
    enabled: !!id && doc?.status === 'indexed',
  });

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const deleteMutation = useMutation<any, Error, void>({
    mutationFn: () => documentsApi.delete(id!),
    onSuccess: () => {
      enqueueSnackbar('Document deleted', { variant: 'info' });
      navigate('/documents');
    },
  });

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const retryMutation = useMutation<any, Error, void>({
    mutationFn: () => documentsApi.retry(id!),
    onSuccess: () => {
      enqueueSnackbar('Retry queued', { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['document', id] });
    },
  });

  if (isLoading) return <LoadingSkeleton rows={6} height={60} />;
  if (!doc) return <Typography>Document not found.</Typography>;

  const mime = getMimeInfo(doc.mime_type);
  const MimeIcon = mime.icon;
  const statusCfg = STATUS_CONFIG[doc.status] ?? STATUS_CONFIG.pending;
  const StatusIcon = statusCfg.icon;

  const dividerColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)';
  const pages = preview?.pages ?? [];

  return (
    <Box sx={{ maxWidth: 900 }}>

      {/* ── Back nav ── */}
      <Button
        size="small"
        startIcon={<ArrowBack sx={{ fontSize: 15 }} />}
        onClick={() => navigate('/documents')}
        sx={{
          mb: 2, color: theme.palette.text.secondary, fontSize: '0.78rem',
          '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)', color: theme.palette.text.primary },
        }}
      >
        Documents
      </Button>

      {/* ── Document Header ── */}
      <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2, mb: 3, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, minWidth: 0 }}>
          <Box sx={{ width: 40, height: 40, borderRadius: '8px', flexShrink: 0, bgcolor: alpha(mime.color, 0.12), display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <MimeIcon sx={{ color: mime.color, fontSize: 22 }} />
          </Box>
          <Box sx={{ minWidth: 0 }}>
            <Typography sx={{ fontWeight: 700, fontSize: '1rem', lineHeight: 1.3, color: isDark ? '#F1F5F9' : '#0F172A', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 500 }}>
              {doc.name}
            </Typography>
            <Typography sx={{ fontSize: '0.72rem', color: theme.palette.text.disabled, mt: 0.2 }}>
              {doc.original_filename} · {formatFileSize(doc.file_size)}
            </Typography>
          </Box>
        </Box>

        <Box sx={{ display: 'flex', gap: 1, flexShrink: 0 }}>
          {doc.status === 'indexed' && (
            <Tooltip title="Open in Viewer">
              <span>
                <Button
                  size="small"
                  variant="outlined"
                  color="primary"
                  startIcon={<FolderOpen sx={{ fontSize: 15 }} />}
                  onClick={() => navigate('/viewer')}
                  sx={{ borderRadius: '6px', fontSize: '0.75rem' }}
                >
                  Open File
                </Button>
              </span>
            </Tooltip>
          )}
          {doc.status === 'failed' && (
            <Button size="small" variant="outlined" color="warning" startIcon={<Replay sx={{ fontSize: 15 }} />}
              onClick={() => retryMutation.mutate()} sx={{ borderRadius: '6px', fontSize: '0.75rem' }}>
              Retry
            </Button>
          )}
          <Button size="small" variant="outlined" startIcon={<Download sx={{ fontSize: 15 }} />}
            component="a" href={documentsApi.downloadUrl(doc.id)} sx={{ borderRadius: '6px', fontSize: '0.75rem' }}>
            Download
          </Button>
          <Button size="small" variant="outlined" color="error" startIcon={<Delete sx={{ fontSize: 15 }} />}
            onClick={() => deleteMutation.mutate()} sx={{ borderRadius: '6px', fontSize: '0.75rem' }}>
            Delete
          </Button>
        </Box>
      </Box>

      {/* ── Horizontal Meta Strip ── */}
      <Box sx={{ display: 'flex', flexWrap: 'wrap', border: `1px solid ${dividerColor}`, borderRadius: '8px', bgcolor: isDark ? alpha('#fff', 0.02) : alpha('#000', 0.01), mb: 3, overflow: 'hidden' }}>
        {[
          { label: 'Status', content: (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
              <StatusIcon sx={{ fontSize: 14, color: statusCfg.color }} />
              <Typography sx={{ fontSize: '0.78rem', fontWeight: 600, color: statusCfg.color }}>{statusCfg.label}</Typography>
            </Box>
          )},
          { label: 'Pages',    value: doc.page_count ?? '—' },
          { label: 'Chunks',   value: doc.chunk_count ?? '—' },
          { label: 'Words',    value: doc.word_count?.toLocaleString() ?? '—' },
          { label: 'Uploaded', value: formatDate(doc.created_at) },
          ...(doc.indexed_at ? [{ label: 'Indexed', value: formatDate(doc.indexed_at) }] : []),
        ].map((item, i, arr) => (
          <Box key={item.label} sx={{ flex: '1 1 110px', px: 2, py: 1.5, borderRight: i < arr.length - 1 ? `1px solid ${dividerColor}` : 'none' }}>
            <Typography sx={{ fontSize: '0.6rem', fontWeight: 600, color: theme.palette.text.disabled, textTransform: 'uppercase', letterSpacing: '0.07em', mb: 0.5 }}>
              {item.label}
            </Typography>
            {'content' in item ? item.content : (
              <Typography sx={{ fontSize: '0.82rem', fontWeight: 600, color: isDark ? '#E2E8F0' : '#1E293B' }}>
                {String(item.value)}
              </Typography>
            )}
          </Box>
        ))}
      </Box>

      {/* ── Error banner ── */}
      {doc.error_message && (
        <Box sx={{ mb: 3, px: 2, py: 1.5, borderRadius: '6px', bgcolor: alpha(theme.palette.error.main, isDark ? 0.1 : 0.05), border: `1px solid ${alpha(theme.palette.error.main, 0.2)}`, display: 'flex', alignItems: 'center', gap: 1 }}>
          <ErrorOutlined sx={{ fontSize: 16, color: theme.palette.error.main, flexShrink: 0 }} />
          <Typography sx={{ fontSize: '0.8rem', color: theme.palette.error.main }}>{doc.error_message}</Typography>
        </Box>
      )}

      {/* ── Usage Analytics ── */}
      {doc.status === 'indexed' && (
        <UsageAnalytics documentId={doc.id} theme={theme} isDark={isDark} dividerColor={dividerColor} />
      )}

      {/* ── Extracted Text ── */}
      {doc.status === 'indexed' ? (
        <Box>
          {/* Section header with Expand button */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2 }}>
            <Typography sx={{ fontSize: '0.82rem', fontWeight: 600, color: isDark ? '#F1F5F9' : '#0F172A' }}>
              Extracted Text
            </Typography>
            {pages.length > 0 && (
              <Chip
                label={`${pages.length} page${pages.length !== 1 ? 's' : ''}`}
                size="small"
                sx={{ height: 18, fontSize: '0.62rem', fontWeight: 600, bgcolor: alpha(theme.palette.primary.main, 0.1), color: theme.palette.primary.main, '& .MuiChip-label': { px: 1 } }}
              />
            )}
            <Box sx={{ flexGrow: 1 }} />
            <Tooltip title="Fullscreen view">
              <IconButton
                size="small"
                onClick={() => setFullscreen(true)}
                sx={{
                  width: 28, height: 28,
                  border: `1px solid ${dividerColor}`,
                  borderRadius: '6px',
                  color: theme.palette.text.secondary,
                  '&:hover': { bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.04)', color: theme.palette.primary.main, borderColor: theme.palette.primary.main },
                }}
              >
                <OpenInFull sx={{ fontSize: 15 }} />
              </IconButton>
            </Tooltip>
          </Box>

          {previewLoading ? (
            <LoadingSkeleton rows={10} height={20} />
          ) : pages.length > 0 ? (
            <PageList pages={pages} isDark={isDark} dividerColor={dividerColor} theme={theme} />
          ) : (
            <Typography sx={{ fontSize: '0.82rem', color: theme.palette.text.disabled, fontStyle: 'italic' }}>
              No extracted text available.
            </Typography>
          )}
        </Box>
      ) : (
        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1.5, py: 6, border: `1px solid ${dividerColor}`, borderRadius: '8px', bgcolor: isDark ? alpha('#fff', 0.01) : alpha('#000', 0.01) }}>
          {doc.status === 'processing' && <CircularProgress size={24} thickness={3} />}
          <Typography sx={{ fontSize: '0.82rem', color: theme.palette.text.secondary }}>
            {doc.status === 'processing' ? 'Document is being processed…'
              : doc.status === 'pending' ? 'Waiting to start processing…'
              : 'Document failed to process.'}
          </Typography>
        </Box>
      )}

      {/* ── Fullscreen Modal ── */}
      <Dialog
        open={fullscreen}
        onClose={() => setFullscreen(false)}
        fullScreen
        slotProps={{
          paper: {
            sx: {
              bgcolor: isDark ? '#060B14' : '#FFFFFF',
              backgroundImage: 'none',
            },
          },
        }}
      >
        {/* Modal Top Bar */}
        <Box
          sx={{
            position: 'sticky', top: 0, zIndex: 10,
            display: 'flex', alignItems: 'center', gap: 1.5,
            px: 3, py: 1.5,
            bgcolor: isDark ? '#060B14' : '#FFFFFF',
            borderBottom: `1px solid ${dividerColor}`,
            backdropFilter: 'blur(8px)',
          }}
        >
          <MimeIcon sx={{ color: mime.color, fontSize: 18 }} />
          <Typography sx={{ fontWeight: 600, fontSize: '0.88rem', color: isDark ? '#F1F5F9' : '#0F172A', flexGrow: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {doc.name}
          </Typography>

          {/* Page jump chips */}
          {pages.length > 1 && (
            <Box sx={{ display: 'flex', gap: 0.5, flexShrink: 0 }}>
              {pages.map((p) => (
                <Chip
                  key={p.page_number}
                  label={`P${p.page_number}`}
                  size="small"
                  onClick={() => {
                    const el = document.getElementById(`page-${p.page_number}`);
                    el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                  }}
                  sx={{
                    height: 22, fontSize: '0.65rem', fontWeight: 600, cursor: 'pointer',
                    bgcolor: alpha(theme.palette.primary.main, 0.08),
                    color: theme.palette.primary.main,
                    '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.16) },
                    '& .MuiChip-label': { px: 0.75 },
                  }}
                />
              ))}
            </Box>
          )}

          <Tooltip title="Close (Esc)">
            <IconButton
              onClick={() => setFullscreen(false)}
              size="small"
              sx={{ ml: 1, color: theme.palette.text.secondary, '&:hover': { color: theme.palette.error.main } }}
            >
              <CloseIcon sx={{ fontSize: 18 }} />
            </IconButton>
          </Tooltip>
        </Box>

        {/* Modal Content */}
        <DialogContent
          sx={{
            p: 0,
            display: 'flex',
            justifyContent: 'center',
            overflowY: 'auto',
          }}
        >
          <Box sx={{ width: '100%', maxWidth: 900, px: 4, py: 4 }}>
            {previewLoading ? (
              <LoadingSkeleton rows={14} height={20} />
            ) : pages.length > 0 ? (
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {pages.map((p, i) => (
                  <Box key={i} id={`page-${p.page_number}`}>
                    {/* Page divider label */}
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2 }}>
                      <Box sx={{ height: 1, flex: 1, bgcolor: dividerColor }} />
                      <Typography sx={{ fontSize: '0.62rem', fontWeight: 700, color: theme.palette.text.disabled, textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap' }}>
                        Page {p.page_number}{p.word_count ? ` · ${p.word_count} words` : ''}
                      </Typography>
                      <Box sx={{ height: 1, flex: 1, bgcolor: dividerColor }} />
                    </Box>

                    {/* Page content — full, untruncated */}
                    <Box
                      sx={{
                        p: 3,
                        borderRadius: '8px',
                        border: `1px solid ${dividerColor}`,
                        bgcolor: isDark ? alpha('#000', 0.15) : alpha(theme.palette.primary.main, 0.01),
                        fontFamily: '"Inter", sans-serif',
                        fontSize: '0.9rem',
                        lineHeight: 2,
                        color: isDark ? '#CBD5E1' : '#1E293B',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                      }}
                    >
                      {p.content}
                    </Box>
                  </Box>
                ))}
              </Box>
            ) : (
              <Typography sx={{ color: theme.palette.text.disabled, fontStyle: 'italic', mt: 4 }}>
                No extracted text available.
              </Typography>
            )}
          </Box>
        </DialogContent>
      </Dialog>

    </Box>
  );
}

