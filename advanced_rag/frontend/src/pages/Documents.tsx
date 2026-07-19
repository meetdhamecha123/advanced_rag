import { useState, useCallback, useEffect } from 'react';
import {
  Box,
  Card,
  CardContent,
  Typography,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Chip,
  IconButton,
  Tooltip,
  LinearProgress,
  TablePagination,
  Tabs,
  Tab,
  alpha,
} from '@mui/material';
import {
  Visibility,
  Download,
  Delete,
  Replay,
  CloudUpload,
  InsertDriveFile,
  FolderOpen,
  CheckCircle,
  ErrorOutline,
  HourglassEmpty,
  AutorenewRounded,
  Close,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useDropzone } from 'react-dropzone';
import { useSnackbar } from 'notistack';
import { useNavigate } from 'react-router-dom';
import PageHeader from '@/components/common/PageHeader';
import ConfirmDialog from '@/components/common/ConfirmDialog';
import LoadingSkeleton from '@/components/common/LoadingSkeleton';
import { documentsApi } from '@/api/documents';
import { getMimeInfo } from '@/utils/mimeIcons';
import { formatFileSize, formatDate } from '@/utils/formatters';
import type { DocumentStatus } from '@/types/document';
import { useTheme } from '@mui/material/styles';

const STATUS_TABS = ['all', 'indexed', 'processing', 'pending', 'failed'] as const;

const STATUS_COLOR_MAP: Record<DocumentStatus, 'success' | 'info' | 'warning' | 'error' | 'default'> = {
  indexed: 'success',
  processing: 'info',
  pending: 'warning',
  failed: 'error',
  deleting: 'default',
};

// ── Upload Progress Tracker ──────────────────────────────────────────────────

type TrackedDoc = {
  id: string;
  name: string;
  status: DocumentStatus;
  done: boolean;
  pct: number;                 // live ingestion % (0–100)
  completed: number | null;
  total: number | null;
};

// Live ingestion percentage from the per-batch chunk counts the pipeline writes to the DB.
// processing with no chunk counts yet = the read/chunk phase → 0 (bar shows indeterminate).
function ingestPct(status: DocumentStatus, completed: number | null, total: number | null): number {
  if (status === 'indexed' || status === 'failed') return 100;
  if (status === 'pending') return 0;
  if (total && total > 0 && completed != null) return Math.min(99, Math.round((completed / total) * 100));
  return 0;
}

// A human stage label that reflects WHERE in the pipeline the doc is.
function stageLabel(status: DocumentStatus, pct: number): string {
  if (status === 'pending') return '⏳ Queued — waiting to start';
  if (status === 'indexed') return '✅ Indexed — ready to query';
  if (status === 'failed') return '❌ Failed — click retry to try again';
  if (status === 'deleting') return '🗑️  Deleting…';
  return pct > 0 ? `⚙️  Embedding & indexing — ${pct}%` : '📄 Reading & chunking…';
}

function UploadProgressTracker({
  tracked,
  onDismiss,
  onRemove,
}: {
  tracked: TrackedDoc[];
  onDismiss: () => void;
  onRemove: (id: string) => void;
}) {
  const isDark = useTheme().palette.mode === 'dark';
  if (tracked.length === 0) return null;
  const allDone = tracked.every((d) => d.done);

  return (
    <Box sx={{
      position: 'fixed', bottom: 24, right: 24, zIndex: 1400,
      width: 320, pointerEvents: 'all',
    }}>
      {/* Header */}
      <Box sx={{
        display: 'flex', alignItems: 'center', gap: 1,
        px: 1.5, py: 0.9,
        borderRadius: '10px 10px 0 0',
        bgcolor: isDark ? '#1E293B' : '#1A1A2E',
        borderBottom: '1px solid rgba(255,255,255,0.07)',
      }}>
        {allDone
          ? <CheckCircle sx={{ fontSize: 14, color: '#22C55E' }} />
          : <AutorenewRounded sx={{
              fontSize: 14, color: '#3B82F6',
              animation: 'spin 1.5s linear infinite',
              '@keyframes spin': { '100%': { transform: 'rotate(360deg)' } },
            }} />
        }
        <Typography sx={{ fontSize: 11.5, fontWeight: 600, color: '#fff', flex: 1 }}>
          {allDone
            ? 'All documents indexed'
            : `Processing ${tracked.filter(d => !d.done).length} document(s)…`}
        </Typography>
        <IconButton size="small" onClick={onDismiss} sx={{ p: 0.25, color: 'rgba(255,255,255,0.45)', '&:hover': { color: '#fff' } }}>
          <Close sx={{ fontSize: 13 }} />
        </IconButton>
      </Box>

      {/* Per-doc rows */}
      <Box sx={{
        bgcolor: isDark ? '#0D1117' : '#0F172A',
        border: '1px solid rgba(255,255,255,0.07)',
        borderTop: 'none',
        borderRadius: '0 0 10px 10px',
        overflow: 'hidden', maxHeight: 300, overflowY: 'auto',
        '&::-webkit-scrollbar': { width: 3 },
        '&::-webkit-scrollbar-thumb': { bgcolor: 'rgba(255,255,255,0.12)', borderRadius: 2 },
      }}>
        {tracked.map((doc, i) => {
          const isActive = doc.status === 'processing' || doc.status === 'pending';
          const isFailed = doc.status === 'failed';
          const barColor = isFailed ? '#EF4444' : doc.status === 'indexed' ? '#22C55E' : '#3B82F6';

          // Indeterminate only during the read/chunk phase (processing, no chunk counts yet);
          // once embedding starts we show the real % from chunks_completed / total_chunks.
          const indeterminate = doc.status === 'pending' || (doc.status === 'processing' && doc.pct === 0);
          return (
            <Box key={doc.id} sx={{
              px: 1.5, py: 1.15,
              borderBottom: i < tracked.length - 1 ? '1px solid rgba(255,255,255,0.05)' : 'none',
            }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.6 }}>
                {doc.status === 'indexed'
                  ? <CheckCircle sx={{ fontSize: 12, color: '#22C55E', flexShrink: 0 }} />
                  : isFailed
                  ? <ErrorOutline sx={{ fontSize: 12, color: '#EF4444', flexShrink: 0 }} />
                  : <HourglassEmpty sx={{ fontSize: 12, color: '#3B82F6', flexShrink: 0 }} />
                }
                <Typography noWrap sx={{ fontSize: 11.5, color: 'rgba(255,255,255,0.85)', flex: 1, fontWeight: 500 }}>
                  {doc.name}
                </Typography>
                {isActive && (
                  <Typography sx={{ fontSize: 11, fontWeight: 800, color: '#60A5FA', flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
                    {doc.pct}%
                  </Typography>
                )}
                {doc.done && (
                  <IconButton size="small" onClick={() => onRemove(doc.id)} sx={{ p: 0.2, color: 'rgba(255,255,255,0.3)', '&:hover': { color: 'rgba(255,255,255,0.7)' } }}>
                    <Close sx={{ fontSize: 11 }} />
                  </IconButton>
                )}
              </Box>

              <LinearProgress
                variant={indeterminate ? 'indeterminate' : 'determinate'}
                value={indeterminate ? undefined : doc.pct}
                sx={{
                  height: 4, borderRadius: 2, mb: 0.5,
                  bgcolor: 'rgba(255,255,255,0.08)',
                  '& .MuiLinearProgress-bar': { borderRadius: 2, bgcolor: barColor, transition: 'transform .35s linear' },
                }}
              />

              <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                <Typography noWrap sx={{ fontSize: 10, color: 'rgba(255,255,255,0.4)' }}>
                  {stageLabel(doc.status, doc.pct)}
                </Typography>
                {isActive && doc.total ? (
                  <Typography sx={{ fontSize: 10, color: 'rgba(255,255,255,0.35)', flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
                    {doc.completed ?? 0}/{doc.total} chunks
                  </Typography>
                ) : null}
              </Box>
            </Box>
          );
        })}
      </Box>
    </Box>
  );
}

// ── Per-doc polling hook ─────────────────────────────────────────────────────

function useDocumentProgress(ids: string[]): TrackedDoc[] {
  const [docs, setDocs] = useState<TrackedDoc[]>([]);
  const idsKey = ids.join(',');

  useEffect(() => {
    if (!idsKey) return;
    let cancelled = false;

    const poll = async () => {
      while (!cancelled) {
        const results: TrackedDoc[] = [];
        for (const id of ids) {
          try {
            const doc = await documentsApi.get(id);
            const status = doc.status as DocumentStatus;
            results.push({
              id: doc.id,
              name: doc.name,
              status,
              done: status === 'indexed' || status === 'failed',
              pct: ingestPct(status, doc.chunks_completed, doc.total_chunks),
              completed: doc.chunks_completed,
              total: doc.total_chunks,
            });
          } catch { /* ignore */ }
        }
        if (!cancelled) setDocs(results);
        if (results.every((d) => d.done)) break;
        await new Promise((r) => setTimeout(r, 1500));
      }
    };

    poll();
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idsKey]);

  return docs;
}

// ── Main Page ────────────────────────────────────────────────────────────────

export default function Documents() {
  const [page, setPage] = useState(0);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [trackingIds, setTrackingIds] = useState<string[]>([]);
  const [showTracker, setShowTracker] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);   // live file-transfer % (browser → server)
  const queryClient = useQueryClient();
  const { enqueueSnackbar } = useSnackbar();
  const navigate = useNavigate();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const filterStatus = statusFilter === 'all' ? undefined : statusFilter;

  const { data, isLoading } = useQuery({
    queryKey: ['documents', 'list', page + 1, 20, filterStatus],
    queryFn: () => documentsApi.list(page + 1, 20, filterStatus),
    refetchInterval: (query) => {
      const docs = query.state.data?.documents ?? [];
      const hasProcessing = docs.some(
        (d) => d.status === 'processing' || d.status === 'pending',
      );
      return hasProcessing ? 1500 : false;
    },
  });

  const trackedDocs = useDocumentProgress(trackingIds);

  const addTracking = (ids: string[]) => {
    setTrackingIds((prev) => [...new Set([...prev, ...ids])]);
    setShowTracker(true);
  };

  const uploadMutation = useMutation({
    mutationFn: (file: File) => documentsApi.upload(file, undefined, setUploadPct),
    onMutate: () => setUploadPct(0),
    onSuccess: (res) => {
      enqueueSnackbar(`Uploaded: ${res.name} — indexing started`, { variant: 'info' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      addTracking([res.document_id]);
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Upload failed: ${err.message}`, { variant: 'error' });
    },
    onSettled: () => setUploadPct(0),
  });

  const batchUploadMutation = useMutation({
    mutationFn: (files: File[]) => documentsApi.batchUpload(files, setUploadPct),
    onMutate: () => setUploadPct(0),
    onSuccess: (results) => {
      enqueueSnackbar(`Uploaded ${results.length} files — indexing started`, { variant: 'info' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      addTracking(results.map((r) => r.document_id));
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Batch upload failed: ${err.message}`, { variant: 'error' });
    },
    onSettled: () => setUploadPct(0),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => documentsApi.delete(id),
    onSuccess: () => {
      enqueueSnackbar('Document deleted', { variant: 'info' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Delete failed: ${err.message}`, { variant: 'error' });
    },
  });

  const retryMutation = useMutation({
    mutationFn: (id: string) => documentsApi.retry(id),
    onSuccess: () => {
      enqueueSnackbar('Retry queued', { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });

  const onDrop = useCallback(
    (files: File[]) => {
      if (files.length === 0) return;
      if (files.length === 1) {
        uploadMutation.mutate(files[0]);
      } else {
        batchUploadMutation.mutate(files);
      }
    },
    [uploadMutation, batchUploadMutation],
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx', '.docm'],
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx', '.xlsm'],
      'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx', '.pptm'],
      'application/msword': ['.doc'],
      'application/vnd.ms-excel': ['.xls'],
      'application/vnd.ms-powerpoint': ['.ppt'],
      'application/vnd.oasis.opendocument.text': ['.odt'],
      'application/vnd.oasis.opendocument.spreadsheet': ['.ods'],
      'text/plain': ['.txt'],
      'text/csv': ['.csv'],
      'text/markdown': ['.md', '.markdown'],
      'image/png': ['.png'],
      'image/jpeg': ['.jpg', '.jpeg'],
      'image/tiff': ['.tiff', '.tif'],
      'image/webp': ['.webp'],
      'image/gif': ['.gif'],
      'image/bmp': ['.bmp'],
    },
  });

  const isUploading = uploadMutation.isPending || batchUploadMutation.isPending;

  return (
    <Box>
      <PageHeader
        title="Document Library"
        subtitle="Upload, manage, and monitor your documents"
      />

      {/* Upload Dropzone */}
      <Card
        {...getRootProps()}
        sx={{
          mb: 3, cursor: 'pointer',
          border: `2px dashed ${isDragActive ? theme.palette.primary.main : theme.palette.divider}`,
          bgcolor: isDragActive
            ? alpha(theme.palette.primary.main, 0.06)
            : 'transparent',
          boxShadow: 'none',
          transition: 'all 0.25s',
          '&:hover': {
            borderColor: theme.palette.primary.main,
            bgcolor: alpha(theme.palette.primary.main, 0.04),
            boxShadow: 'none',
          },
        }}
      >
        <input {...getInputProps()} />
        <CardContent sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', py: isUploading ? 3 : 5, gap: 1 }}>
          <Box sx={{
            width: 64, height: 64, borderRadius: '50%',
            bgcolor: alpha(theme.palette.primary.main, 0.1),
            display: 'flex', alignItems: 'center', justifyContent: 'center', mb: 1,
          }}>
            <CloudUpload sx={{ fontSize: 32, color: theme.palette.primary.main }} />
          </Box>
          <Typography variant="h6" sx={{ fontWeight: 700 }}>
            {isDragActive ? 'Drop files here...' : 'Drag & drop files or click to browse'}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            PDF, DOCX, XLSX, PPTX, CSV, TXT, MD, PNG, JPG — up to 100MB each
          </Typography>
          {isUploading && (
            <Box sx={{ width: '60%', mt: 1 }}>
              <LinearProgress
                variant={uploadPct > 0 && uploadPct < 100 ? 'determinate' : 'indeterminate'}
                value={uploadPct}
                sx={{ borderRadius: 2, height: 6, '& .MuiLinearProgress-bar': { transition: 'transform .2s linear' } }}
              />
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block', textAlign: 'center', fontSize: 10.5, fontWeight: 600 }}>
                {uploadPct >= 100 ? 'Upload complete — starting indexing…' : `Uploading… ${uploadPct}%`}
              </Typography>
            </Box>
          )}
        </CardContent>
      </Card>

      {/* Status Filter Tabs */}
      <Tabs
        value={statusFilter}
        onChange={(_, v) => { setStatusFilter(v); setPage(0); }}
        sx={{
          mb: 2,
          '& .MuiTab-root': { textTransform: 'capitalize', minHeight: 40, fontWeight: 600 },
          '& .MuiTabs-indicator': { height: 3, borderRadius: '3px 3px 0 0' },
        }}
      >
        {STATUS_TABS.map((tab) => (
          <Tab key={tab} label={tab} value={tab} />
        ))}
      </Tabs>

      {/* Document Table */}
      {isLoading ? (
        <LoadingSkeleton rows={6} height={48} />
      ) : (
        <Card>
          <TableContainer>
            <Table>
              <TableHead>
                <TableRow>
                  {['Name', 'Type', 'Size', 'Status', 'Pages', 'Chunks', 'Uploaded', 'Actions'].map((h) => (
                    <TableCell
                      key={h}
                      align={['Pages', 'Chunks'].includes(h) ? 'right' : h === 'Actions' ? 'center' : 'left'}
                      sx={{
                        fontWeight: 700, fontSize: '0.75rem',
                        textTransform: 'uppercase', letterSpacing: '0.06em',
                        color: theme.palette.text.secondary,
                        bgcolor: isDark ? alpha('#000', 0.2) : alpha(theme.palette.primary.main, 0.03),
                        borderColor: theme.palette.divider, py: 1.5,
                      }}
                    >
                      {h}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {data?.documents.map((doc) => {
                  const mime = getMimeInfo(doc.mime_type);
                  const MimeIcon = mime.icon;
                  const isProcessing = doc.status === 'processing' || doc.status === 'pending';
                  return (
                    <TableRow
                      key={doc.id} hover
                      sx={{ cursor: 'pointer', transition: 'background-color 0.15s', '&:last-child td': { borderBottom: 'none' } }}
                      onClick={() => navigate(`/documents/${doc.id}`)}
                    >
                      <TableCell sx={{ py: 1.5 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                          <InsertDriveFile sx={{ fontSize: 18, color: mime.color, flexShrink: 0 }} />
                          <Typography variant="body2" noWrap sx={{ fontWeight: 600, maxWidth: 200 }}>{doc.name}</Typography>
                        </Box>
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Chip
                          icon={<MimeIcon sx={{ fontSize: 14 }} />}
                          label={mime.label} size="small"
                          sx={{ borderColor: alpha(mime.color, 0.3), color: mime.color, bgcolor: alpha(mime.color, 0.08), fontWeight: 700, fontSize: '0.68rem', height: 22 }}
                        />
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Typography variant="body2" color="text.secondary">{formatFileSize(doc.file_size)}</Typography>
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Box>
                          <Chip label={doc.status} size="small" color={STATUS_COLOR_MAP[doc.status]} sx={{ fontWeight: 700, fontSize: '0.68rem', height: 22 }} />
                          {isProcessing && (() => {
                            const pct = ingestPct(doc.status, doc.chunks_completed, doc.total_chunks);
                            const indet = doc.status === 'pending' || (doc.status === 'processing' && pct === 0);
                            return (
                              <Box sx={{ mt: 0.75, minWidth: 130 }}>
                                <LinearProgress
                                  variant={indet ? 'indeterminate' : 'determinate'}
                                  value={indet ? undefined : pct}
                                  sx={{ borderRadius: 2, height: 4, '& .MuiLinearProgress-bar': { transition: 'transform .35s linear' } }}
                                />
                                <Typography sx={{ fontSize: 9.5, color: 'text.disabled', mt: 0.3, fontVariantNumeric: 'tabular-nums' }}>
                                  {doc.status === 'pending'
                                    ? 'Queued for processing…'
                                    : pct > 0
                                    ? `Embedding — ${pct}% (${doc.chunks_completed}/${doc.total_chunks})`
                                    : 'Reading & chunking…'}
                                </Typography>
                              </Box>
                            );
                          })()}
                        </Box>
                      </TableCell>
                      <TableCell align="right" sx={{ py: 1.5, color: theme.palette.text.secondary, fontSize: '0.85rem' }}>{doc.page_count ?? '—'}</TableCell>
                      <TableCell align="right" sx={{ py: 1.5, color: theme.palette.text.secondary, fontSize: '0.85rem' }}>{doc.chunk_count ?? '—'}</TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Typography variant="body2" color="text.secondary">{formatDate(doc.created_at)}</Typography>
                      </TableCell>
                      <TableCell align="center" sx={{ py: 1.5 }} onClick={(e) => e.stopPropagation()}>
                        <Tooltip title={doc.status !== 'indexed' ? 'Not indexed yet' : 'Open document'}>
                          <span>
                            <IconButton size="small" disabled={doc.status !== 'indexed'} onClick={() => navigate(`/documents/${doc.id}`)} sx={{ color: theme.palette.text.secondary, '&:hover': { color: theme.palette.primary.main } }}>
                              <FolderOpen fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                        <Tooltip title="Details">
                          <IconButton size="small" sx={{ color: theme.palette.text.secondary }} onClick={() => navigate(`/documents/${doc.id}`)}>
                            <Visibility fontSize="small" />
                          </IconButton>
                        </Tooltip>
                        <Tooltip title="Download">
                          <IconButton size="small" sx={{ color: theme.palette.text.secondary }} component="a" href={documentsApi.downloadUrl(doc.id)} target="_blank">
                            <Download fontSize="small" />
                          </IconButton>
                        </Tooltip>
                        {doc.status === 'failed' && (
                          <Tooltip title="Retry">
                            <IconButton size="small" color="warning" onClick={() => retryMutation.mutate(doc.id)}>
                              <Replay fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        )}
                        <Tooltip title="Delete">
                          <IconButton size="small" color="error" onClick={() => setDeleteId(doc.id)}>
                            <Delete fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </TableCell>
                    </TableRow>
                  );
                })}
                {data?.documents.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={8} align="center" sx={{ py: 8 }}>
                      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1.5 }}>
                        <CloudUpload sx={{ fontSize: 40, color: theme.palette.text.disabled }} />
                        <Typography color="text.secondary" sx={{ fontWeight: 500 }}>
                          No documents found. Upload your first file above!
                        </Typography>
                      </Box>
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>
          {data && data.total > 20 && (
            <TablePagination
              component="div" count={data.total} page={page}
              onPageChange={(_, p) => setPage(p)}
              rowsPerPage={20} rowsPerPageOptions={[20]}
            />
          )}
        </Card>
      )}

      <ConfirmDialog
        open={!!deleteId}
        title="Delete Document"
        message="This will permanently remove the document, its vectors, and cached responses."
        confirmLabel="Delete"
        severity="error"
        onConfirm={() => { if (deleteId) deleteMutation.mutate(deleteId); setDeleteId(null); }}
        onCancel={() => setDeleteId(null)}
      />

      {/* Real-time Upload Progress Panel (bottom-right) */}
      {showTracker && (
        <UploadProgressTracker
          tracked={trackedDocs}
          onDismiss={() => { setShowTracker(false); setTrackingIds([]); }}
          onRemove={(id) => setTrackingIds((prev) => prev.filter((x) => x !== id))}
        />
      )}
    </Box>
  );
}
