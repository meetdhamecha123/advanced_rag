import { useState, useCallback } from 'react';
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

export default function Documents() {
  const [page, setPage] = useState(0);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [deleteId, setDeleteId] = useState<string | null>(null);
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
      return hasProcessing ? 3000 : false;
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => documentsApi.upload(file),
    onSuccess: (res) => {
      enqueueSnackbar(`Uploaded: ${res.name}`, { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Upload failed: ${err.message}`, { variant: 'error' });
    },
  });

  const batchUploadMutation = useMutation({
    mutationFn: (files: File[]) => documentsApi.batchUpload(files),
    onSuccess: (results) => {
      enqueueSnackbar(`Uploaded ${results.length} files`, { variant: 'success' });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
    onError: (err: Error) => {
      enqueueSnackbar(`Batch upload failed: ${err.message}`, { variant: 'error' });
    },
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
      // PDF
      'application/pdf': ['.pdf'],
      // Modern Office (Open XML)
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx', '.docm'],
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx', '.xlsm'],
      'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx', '.pptm'],
      // Legacy Office
      'application/msword': ['.doc'],
      'application/vnd.ms-excel': ['.xls'],
      'application/vnd.ms-powerpoint': ['.ppt'],
      // ODF / LibreOffice
      'application/vnd.oasis.opendocument.text': ['.odt'],
      'application/vnd.oasis.opendocument.spreadsheet': ['.ods'],
      // Text / markup
      'text/plain': ['.txt'],
      'text/csv': ['.csv'],
      'text/markdown': ['.md', '.markdown'],
      // Images
      'image/png': ['.png'],
      'image/jpeg': ['.jpg', '.jpeg'],
      'image/tiff': ['.tiff', '.tif'],
      'image/webp': ['.webp'],
      'image/gif': ['.gif'],
      'image/bmp': ['.bmp'],
    },
  });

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
          mb: 3,
          cursor: 'pointer',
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
        <CardContent
          sx={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            py: 5,
            gap: 1,
          }}
        >
          <Box
            sx={{
              width: 64,
              height: 64,
              borderRadius: '50%',
              bgcolor: alpha(theme.palette.primary.main, 0.1),
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              mb: 1,
            }}
          >
            <CloudUpload sx={{ fontSize: 32, color: theme.palette.primary.main }} />
          </Box>
          <Typography variant="h6" sx={{ fontWeight: 700 }}>
            {isDragActive ? 'Drop files here...' : 'Drag & drop files or click to browse'}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            PDF, DOCX, XLSX, PPTX, DOC, XLS, CSV, TXT, MD, PNG, JPG, TIFF, WEBP — up to 100MB each
          </Typography>
          {(uploadMutation.isPending || batchUploadMutation.isPending) && (
            <LinearProgress sx={{ width: '50%', mt: 1.5, borderRadius: 2, height: 4 }} />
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
                        fontWeight: 700,
                        fontSize: '0.75rem',
                        textTransform: 'uppercase',
                        letterSpacing: '0.06em',
                        color: theme.palette.text.secondary,
                        bgcolor: isDark
                          ? alpha('#000', 0.2)
                          : alpha(theme.palette.primary.main, 0.03),
                        borderColor: theme.palette.divider,
                        py: 1.5,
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
                  return (
                    <TableRow
                      key={doc.id}
                      hover
                      sx={{
                        cursor: 'pointer',
                        transition: 'background-color 0.15s',
                        '&:last-child td': { borderBottom: 'none' },
                      }}
                      onClick={() => navigate(`/documents/${doc.id}`)}
                    >
                      <TableCell sx={{ py: 1.5 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                          <InsertDriveFile sx={{ fontSize: 18, color: mime.color, flexShrink: 0 }} />
                          <Typography variant="body2" noWrap sx={{ fontWeight: 600, maxWidth: 200 }}>
                            {doc.name}
                          </Typography>
                        </Box>
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Chip
                          icon={<MimeIcon sx={{ fontSize: 14 }} />}
                          label={mime.label}
                          size="small"
                          sx={{
                            borderColor: alpha(mime.color, 0.3),
                            color: mime.color,
                            bgcolor: alpha(mime.color, 0.08),
                            fontWeight: 700,
                            fontSize: '0.68rem',
                            height: 22,
                          }}
                        />
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Typography variant="body2" color="text.secondary">
                          {formatFileSize(doc.file_size)}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Box>
                          <Chip
                            label={doc.status}
                            size="small"
                            color={STATUS_COLOR_MAP[doc.status]}
                            sx={{ fontWeight: 700, fontSize: '0.68rem', height: 22 }}
                          />
                          {doc.status === 'processing' &&
                            doc.chunks_completed != null &&
                            doc.total_chunks != null && (
                              <LinearProgress
                                variant="determinate"
                                value={(doc.chunks_completed / doc.total_chunks) * 100}
                                sx={{ mt: 0.75, borderRadius: 2, height: 3 }}
                              />
                            )}
                        </Box>
                      </TableCell>
                      <TableCell align="right" sx={{ py: 1.5, color: theme.palette.text.secondary, fontSize: '0.85rem' }}>
                        {doc.page_count ?? '—'}
                      </TableCell>
                      <TableCell align="right" sx={{ py: 1.5, color: theme.palette.text.secondary, fontSize: '0.85rem' }}>
                        {doc.chunk_count ?? '—'}
                      </TableCell>
                      <TableCell sx={{ py: 1.5 }}>
                        <Typography variant="body2" color="text.secondary">
                          {formatDate(doc.created_at)}
                        </Typography>
                      </TableCell>
                      <TableCell align="center" sx={{ py: 1.5 }} onClick={(e) => e.stopPropagation()}>
                        {/* Open in viewer page */}
                        <Tooltip title={doc.status !== 'indexed' ? 'Not indexed yet' : 'Open in Viewer'}>
                          <span>
                            <IconButton
                              size="small"
                              disabled={doc.status !== 'indexed'}
                              onClick={() => navigate('/viewer')}
                              sx={{ color: theme.palette.text.secondary, '&:hover': { color: theme.palette.primary.main } }}
                            >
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
                          <IconButton
                            size="small"
                            sx={{ color: theme.palette.text.secondary }}
                            component="a"
                            href={documentsApi.downloadUrl(doc.id)}
                            target="_blank"
                          >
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
              component="div"
              count={data.total}
              page={page}
              onPageChange={(_, p) => setPage(p)}
              rowsPerPage={20}
              rowsPerPageOptions={[20]}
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
        onConfirm={() => {
          if (deleteId) deleteMutation.mutate(deleteId);
          setDeleteId(null);
        }}
        onCancel={() => setDeleteId(null)}
      />
    </Box>
  );
}
