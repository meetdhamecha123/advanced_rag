/**
 * ConnectionDialog — Enterprise-grade modal for creating database connections.
 *
 * Design: Linear / Vercel / Supabase inspired — dark-first, content-dense,
 * sticky header + footer, scrollable body, zero layout overflow.
 *
 * Three modes (pill-tab switcher):
 *   1. File Path  — SQLite / CSV / Excel / Parquet / JSON (container path)
 *   2. Upload     — Drag-and-drop file
 *   3. Server     — PostgreSQL / MySQL / SQL Server (hostname + credentials)
 */

import { useState, useCallback } from 'react';
import {
  Dialog, TextField, Box, Typography, Alert,
  CircularProgress, InputAdornment, IconButton, alpha, Switch,
  FormControlLabel,
} from '@mui/material';
import {
  Storage, FileUpload, Visibility, VisibilityOff,
  Dns, Close, CheckCircleRounded, Lock,
} from '@mui/icons-material';
import { useTheme } from '@mui/material/styles';
import { useDropzone } from 'react-dropzone';
import { databaseApi } from '@/api/database';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import { useSnackbar } from 'notistack';
import { useQueryClient } from '@tanstack/react-query';
import { DB_TYPE_META, type DbTypeKey } from './dbTypesMeta';

// ─── Constants ────────────────────────────────────────────────────────────────
const FILE_TYPES: DbTypeKey[] = ['sqlite', 'csv', 'excel', 'parquet', 'json'];
const SERVER_TYPES: DbTypeKey[] = ['postgresql', 'mysql', 'mssql'];

type TabId = 'file' | 'upload' | 'server';
const TABS: { id: TabId; label: string; icon: React.ReactNode }[] = [
  { id: 'file',   label: 'File Path', icon: <Storage   sx={{ fontSize: 14 }} /> },
  { id: 'upload', label: 'Upload',    icon: <FileUpload sx={{ fontSize: 14 }} /> },
  { id: 'server', label: 'Server',    icon: <Dns       sx={{ fontSize: 14 }} /> },
];

// ─── Sub-components ───────────────────────────────────────────────────────────

/** Section label — all-caps with letter spacing */
function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <Typography
      sx={{
        fontSize: 10.5, fontWeight: 700, letterSpacing: '0.1em',
        textTransform: 'uppercase', color: 'text.disabled', mb: 1.25,
      }}
    >
      {children}
    </Typography>
  );
}

/** Equal-height, equal-width DB type cards */
function TypeCard({
  dbKey, isSelected, onClick,
}: {
  dbKey: DbTypeKey; isSelected: boolean; onClick: () => void;
}) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const meta = DB_TYPE_META[dbKey];
  const Icon = meta.icon;

  return (
    <Box
      role="button"
      tabIndex={0}
      aria-pressed={isSelected}
      aria-label={`Select ${meta.label}`}
      onClick={onClick}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(); } }}
      sx={{
        flex: '1 1 0',          // all cards same width
        minWidth: 0,            // prevent blowout
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start',
        gap: 1,
        p: 1.5,
        borderRadius: '10px',
        border: '1px solid',
        borderColor: isSelected
          ? meta.color
          : isDark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.07)',
        bgcolor: isSelected
          ? alpha(meta.color, isDark ? 0.12 : 0.05)
          : isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.01)',
        boxShadow: isSelected
          ? `0 0 0 1px ${alpha(meta.color, 0.35)}, 0 2px 8px ${alpha(meta.color, 0.1)}`
          : 'none',
        cursor: 'pointer',
        transition: 'all 0.18s cubic-bezier(0.4, 0, 0.2, 1)',
        outline: 'none',
        '&:hover': {
          borderColor: isSelected ? meta.color : alpha(meta.color, 0.5),
          bgcolor: alpha(meta.color, isDark ? 0.08 : 0.03),
          transform: 'translateY(-1px)',
        },
        '&:focus-visible': {
          boxShadow: `0 0 0 2px ${meta.color}`,
        },
      }}
    >
      {/* Icon badge */}
      <Box
        sx={{
          width: 32, height: 32,
          borderRadius: '8px',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          bgcolor: alpha(meta.color, 0.12),
          color: meta.color,
          flexShrink: 0,
        }}
      >
        <Icon size={17} />
      </Box>

      {/* Label + ext — aligned block */}
      <Box sx={{ minWidth: 0, width: '100%' }}>
        <Typography
          sx={{
            fontSize: 12, fontWeight: 600,
            color: isSelected ? meta.color : 'text.primary',
            lineHeight: 1.3, mb: 0.25,
            whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
          }}
        >
          {meta.label}
        </Typography>
        <Typography
          sx={{
            fontSize: 10, color: 'text.disabled', lineHeight: 1.2,
            whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
          }}
        >
          {meta.ext}
        </Typography>
      </Box>

      {/* Selected check */}
      {isSelected && (
        <CheckCircleRounded
          sx={{
            position: 'absolute', top: 8, right: 8,
            fontSize: 14, color: meta.color, opacity: 0.9,
          }}
        />
      )}
    </Box>
  );
}

// ─── Main Component ───────────────────────────────────────────────────────────
export default function ConnectionDialog() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const { enqueueSnackbar } = useSnackbar();
  const qc = useQueryClient();
  const { connectionDialogOpen, setConnectionDialogOpen, setActiveConnection, setSchema } = useDatabaseStore();

  // ── Tab
  const [activeTab, setActiveTab] = useState<TabId>('file');

  // ── Loading / form state
  const [loading, setLoading] = useState(false);
  const [showPass, setShowPass] = useState(false);

  // ── Shared
  const [connName, setConnName] = useState('');
  const [connType, setConnType] = useState<DbTypeKey>('sqlite');

  // ── File tab
  const [filePath, setFilePath] = useState('');

  // ── Upload tab
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);

  // ── Server tab
  const [serverType, setServerType] = useState<DbTypeKey>('postgresql');
  const [host, setHost] = useState('');
  const [port, setPort] = useState('');
  const [dbName, setDbName] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [ssl, setSsl] = useState(false);

  // ── Dropzone
  const onDrop = useCallback((files: File[]) => setUploadedFile(files[0] ?? null), []);
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    accept: { 'application/*': ['.db', '.sqlite', '.sqlite3', '.csv', '.tsv', '.xlsx', '.xls', '.parquet', '.json'] },
    maxFiles: 1,
    onDrop,
  });

  // ── Reset
  const resetForm = () => {
    setConnName(''); setConnType('sqlite'); setFilePath('');
    setUploadedFile(null); setServerType('postgresql');
    setHost(''); setPort(''); setDbName('');
    setUsername(''); setPassword(''); setSsl(false);
    setShowPass(false); setLoading(false); setActiveTab('file');
  };

  const handleClose = () => { setConnectionDialogOpen(false); resetForm(); };

  // ── Handlers
  const handleFileConnect = async () => {
    if (!filePath.trim()) return;
    setLoading(true);
    try {
      const config = await databaseApi.createConnection({
        name: connName || filePath.split('/').pop()?.replace(/\.[^.]+$/, '') || 'Connection',
        connector_type: connType,
        file_path: filePath.trim(),
      });
      const s = await databaseApi.getSchema(config.id);
      setSchema(config.id, s); setActiveConnection(config.id);
      qc.invalidateQueries({ queryKey: ['db-connections'] });
      enqueueSnackbar(`Connected: ${config.name}`, { variant: 'success' });
      handleClose();
    } catch (e: unknown) { enqueueSnackbar((e as Error).message, { variant: 'error' }); }
    finally { setLoading(false); }
  };

  const handleUpload = async () => {
    if (!uploadedFile) return;
    setLoading(true);
    try {
      const result = await databaseApi.uploadFile(uploadedFile, connName || undefined);
      const s = await databaseApi.getSchema(result.connection_id);
      setSchema(result.connection_id, s); setActiveConnection(result.connection_id);
      qc.invalidateQueries({ queryKey: ['db-connections'] });
      enqueueSnackbar(`Uploaded: ${result.name} (${result.tables.length} tables)`, { variant: 'success' });
      handleClose();
    } catch (e: unknown) { enqueueSnackbar((e as Error).message, { variant: 'error' }); }
    finally { setLoading(false); }
  };

  const handleServerConnect = async () => {
    if (!host.trim() || !dbName.trim()) return;
    setLoading(true);
    try {
      const config = await databaseApi.createConnection({
        name: connName || `${serverType}://${host}/${dbName}`,
        connector_type: serverType,
        host: host.trim(), port: port ? parseInt(port) : undefined,
        database: dbName.trim(),
        username: username.trim() || undefined,
        password: password || undefined, ssl,
      });
      const s = await databaseApi.getSchema(config.id);
      setSchema(config.id, s); setActiveConnection(config.id);
      qc.invalidateQueries({ queryKey: ['db-connections'] });
      enqueueSnackbar(`Connected: ${config.name}`, { variant: 'success' });
      handleClose();
    } catch (e: unknown) { enqueueSnackbar((e as Error).message, { variant: 'error' }); }
    finally { setLoading(false); }
  };

  const canSubmit = activeTab === 'file' ? filePath.trim().length > 0
    : activeTab === 'upload' ? !!uploadedFile
    : host.trim().length > 0 && dbName.trim().length > 0;

  const handleSubmit = activeTab === 'file' ? handleFileConnect
    : activeTab === 'upload' ? handleUpload
    : handleServerConnect;

  // ── Design tokens
  const surfaceBg   = isDark ? '#0E1117' : '#FFFFFF';
  const headerBg    = isDark ? '#0A0D13' : '#FAFAFA';
  const bodyBg      = isDark ? '#0E1117' : '#FFFFFF';
  const footerBg    = isDark ? '#0A0D13' : '#F8F9FB';
  const dividerCol  = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)';
  const inputBg     = isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.02)';

  // Input sx override (consistent across all fields)
  const inputSx = {
    '& .MuiOutlinedInput-root': {
      bgcolor: inputBg,
      borderRadius: '8px',
      fontSize: 13,
      '& fieldset': { borderColor: dividerCol, borderWidth: '1px' },
      '&:hover fieldset': { borderColor: isDark ? 'rgba(255,255,255,0.18)' : 'rgba(0,0,0,0.18)' },
      '&.Mui-focused': {
        bgcolor: isDark ? 'rgba(255,255,255,0.06)' : '#fff',
        boxShadow: `0 0 0 3px ${alpha(theme.palette.primary.main, 0.15)}`,
      },
      '&.Mui-focused fieldset': { borderColor: theme.palette.primary.main, borderWidth: '1px' },
    },
    '& .MuiInputLabel-root': { fontSize: 13 },
    '& .MuiFormHelperText-root': { fontSize: 11, mx: 0, mt: 0.5 },
  };

  return (
    <Dialog
      open={connectionDialogOpen}
      onClose={handleClose}
      maxWidth="sm"
      fullWidth
      aria-labelledby="conn-dialog-title"
      PaperProps={{
        sx: {
          borderRadius: '14px',
          backgroundImage: 'none',
          bgcolor: surfaceBg,
          border: `1px solid ${dividerCol}`,
          boxShadow: isDark
            ? '0 24px 80px rgba(0,0,0,0.7), 0 0 0 1px rgba(255,255,255,0.04)'
            : '0 24px 80px rgba(0,0,0,0.18), 0 0 0 1px rgba(0,0,0,0.06)',
          // ← KEY: limit height, let content scroll
          maxHeight: 'min(90vh, 680px)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        },
      }}
      sx={{
        '& .MuiBackdrop-root': {
          backdropFilter: 'blur(6px)',
          bgcolor: isDark ? 'rgba(0,0,0,0.75)' : 'rgba(15,20,35,0.45)',
        },
      }}
    >
      {/* ══════════════════ STICKY HEADER ══════════════════════════════════ */}
      <Box
        id="conn-dialog-title"
        sx={{
          px: 2.5, py: 2,
          display: 'flex', alignItems: 'center', gap: 1.5,
          bgcolor: headerBg,
          borderBottom: `1px solid ${dividerCol}`,
          flexShrink: 0,
        }}
      >
        {/* Icon */}
        <Box
          sx={{
            width: 38, height: 38, borderRadius: '10px', flexShrink: 0,
            background: `linear-gradient(135deg, ${theme.palette.primary.main}, ${theme.palette.secondary?.main ?? theme.palette.primary.dark})`,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            boxShadow: `0 4px 12px ${alpha(theme.palette.primary.main, 0.35)}`,
          }}
        >
          <Storage sx={{ color: '#fff', fontSize: 19 }} />
        </Box>

        {/* Title + subtitle */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontSize: 14, fontWeight: 700, color: 'text.primary', lineHeight: 1.3 }}>
            New Connection
          </Typography>
          <Typography sx={{ fontSize: 11.5, color: 'text.disabled', lineHeight: 1.4 }}>
            Connect a database, file, or upload data
          </Typography>
        </Box>

        {/* Close */}
        <IconButton
          size="small"
          onClick={handleClose}
          aria-label="Close dialog"
          sx={{
            color: 'text.disabled', p: 0.75, borderRadius: '8px',
            '&:hover': { bgcolor: alpha('#fff', isDark ? 0.07 : 0.0), color: 'text.primary' },
          }}
        >
          <Close sx={{ fontSize: 17 }} />
        </IconButton>
      </Box>

      {/* ══════════════════ PILL TAB SWITCHER ═════════════════════════════ */}
      <Box
        sx={{
          px: 2.5, pt: 1.75, pb: 0,
          bgcolor: bodyBg,
          flexShrink: 0,
        }}
      >
        <Box
          role="tablist"
          aria-label="Connection type"
          sx={{
            display: 'inline-flex',
            gap: 0.5,
            p: '3px',
            borderRadius: '10px',
            bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.05)',
          }}
        >
          {TABS.map(({ id, label, icon }) => {
            const isActive = activeTab === id;
            return (
              <Box
                key={id}
                role="tab"
                tabIndex={isActive ? 0 : -1}
                aria-selected={isActive}
                aria-controls={`tabpanel-${id}`}
                id={`tab-${id}`}
                onClick={() => setActiveTab(id)}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setActiveTab(id); }}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.75,
                  px: 1.5, py: 0.75,
                  borderRadius: '7px',
                  cursor: 'pointer',
                  fontSize: 12.5, fontWeight: 600,
                  color: isActive ? 'text.primary' : 'text.disabled',
                  bgcolor: isActive
                    ? isDark ? 'rgba(255,255,255,0.1)' : '#fff'
                    : 'transparent',
                  boxShadow: isActive
                    ? isDark ? '0 1px 4px rgba(0,0,0,0.4)' : '0 1px 4px rgba(0,0,0,0.08)'
                    : 'none',
                  transition: 'all 0.18s ease',
                  userSelect: 'none',
                  outline: 'none',
                  '&:hover': {
                    color: 'text.primary',
                    bgcolor: isActive
                      ? undefined
                      : isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.04)',
                  },
                  '&:focus-visible': {
                    boxShadow: `0 0 0 2px ${theme.palette.primary.main}`,
                  },
                }}
              >
                {icon}
                {label}
              </Box>
            );
          })}
        </Box>
      </Box>

      {/* ══════════════════ SCROLLABLE BODY ════════════════════════════════ */}
      <Box
        role="tabpanel"
        id={`tabpanel-${activeTab}`}
        aria-labelledby={`tab-${activeTab}`}
        sx={{
          flex: 1,
          overflowY: 'auto',
          overflowX: 'hidden',
          px: 2.5, pt: 2, pb: 0.5,
          bgcolor: bodyBg,
          // Minimal modern scrollbar
          '&::-webkit-scrollbar': { width: 4 },
          '&::-webkit-scrollbar-track': { background: 'transparent' },
          '&::-webkit-scrollbar-thumb': {
            background: isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)',
            borderRadius: 4,
          },
        }}
      >
        {/* ── Connection Name (shared) ───────────────────────────────────── */}
        <Box sx={{ mb: 2 }}>
          <SectionLabel>Connection Name</SectionLabel>
          <TextField
            value={connName}
            onChange={(e) => setConnName(e.target.value)}
            size="small"
            fullWidth
            placeholder="My Database — optional"
            sx={inputSx}
          />
        </Box>

        {/* ══════════ Tab: File Path ══════════════════════════════════════ */}
        {activeTab === 'file' && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, pb: 1 }}>
            {/* DB type grid */}
            <Box>
              <SectionLabel>Database Type</SectionLabel>
              <Box
                sx={{
                  display: 'flex', gap: 1, flexWrap: 'nowrap',
                  // on very small dialogs allow wrap
                  '@media (max-width: 480px)': { flexWrap: 'wrap' },
                }}
              >
                {FILE_TYPES.map((key) => (
                  <Box key={key} sx={{ flex: '1 1 0', minWidth: 0, position: 'relative' }}>
                    <TypeCard
                      dbKey={key}
                      isSelected={connType === key}
                      onClick={() => setConnType(key)}
                    />
                  </Box>
                ))}
              </Box>
            </Box>

            {/* File path field */}
            <Box>
              <SectionLabel>File Path</SectionLabel>
              <TextField
                value={filePath}
                onChange={(e) => setFilePath(e.target.value)}
                size="small"
                fullWidth
                placeholder={DB_TYPE_META[connType].placeholder}
                helperText="Absolute path inside the Docker container"
                InputProps={{
                  startAdornment: (
                    <InputAdornment position="start">
                      {(() => {
                        const Icon = DB_TYPE_META[connType].icon;
                        return <Icon size={17} />;
                      })()}
                    </InputAdornment>
                  ),
                }}
                sx={inputSx}
              />
            </Box>
          </Box>
        )}

        {/* ══════════ Tab: Upload ════════════════════════════════════════= */}
        {activeTab === 'upload' && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, pb: 1 }}>
            <Box>
              <SectionLabel>File</SectionLabel>
              <Box
                {...getRootProps()}
                sx={{
                  border: '1.5px dashed',
                  borderColor: isDragActive
                    ? theme.palette.primary.main
                    : isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)',
                  borderRadius: '12px',
                  py: uploadedFile ? 2.5 : 3.5,
                  px: 3,
                  textAlign: 'center',
                  cursor: 'pointer',
                  bgcolor: isDragActive
                    ? alpha(theme.palette.primary.main, 0.06)
                    : isDark ? 'rgba(255,255,255,0.02)' : 'rgba(0,0,0,0.01)',
                  transition: 'all 0.2s ease',
                  '&:hover': {
                    borderColor: alpha(theme.palette.primary.main, 0.5),
                    bgcolor: alpha(theme.palette.primary.main, 0.03),
                  },
                  '&:focus-visible': {
                    outline: `2px solid ${theme.palette.primary.main}`,
                    outlineOffset: 2,
                  },
                }}
              >
                <input {...getInputProps()} aria-label="Upload database file" />
                {uploadedFile ? (
                  <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.75 }}>
                    <CheckCircleRounded sx={{ fontSize: 36, color: 'success.main' }} />
                    <Typography sx={{ fontSize: 13, fontWeight: 600, color: 'text.primary' }}>
                      {uploadedFile.name}
                    </Typography>
                    <Typography sx={{ fontSize: 11.5, color: 'text.disabled' }}>
                      {(uploadedFile.size / 1024).toFixed(1)} KB · Click to change
                    </Typography>
                  </Box>
                ) : (
                  <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.75 }}>
                    <FileUpload sx={{ fontSize: 34, color: 'text.disabled', mb: 0.5 }} />
                    <Typography sx={{ fontSize: 13, fontWeight: 500, color: 'text.secondary' }}>
                      {isDragActive ? 'Drop it here!' : 'Drag & drop or click to select'}
                    </Typography>
                    <Typography sx={{ fontSize: 11, color: 'text.disabled', letterSpacing: '0.02em' }}>
                      .db · .csv · .xlsx · .json · .parquet
                    </Typography>
                  </Box>
                )}
              </Box>
            </Box>

            {uploadedFile && (
              <Alert
                severity="info"
                variant="outlined"
                icon={false}
                sx={{
                  borderRadius: '8px',
                  borderColor: alpha(theme.palette.info.main, 0.3),
                  bgcolor: alpha(theme.palette.info.main, isDark ? 0.08 : 0.04),
                  py: 0.75, px: 1.5,
                  '& .MuiAlert-message': { fontSize: 12, color: 'text.secondary', p: 0 },
                }}
              >
                File will be uploaded and auto-parsed by DuckDB.
              </Alert>
            )}
          </Box>
        )}

        {/* ══════════ Tab: Server ════════════════════════════════════════= */}
        {activeTab === 'server' && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, pb: 1 }}>
            {/* Engine selector */}
            <Box>
              <SectionLabel>Database Engine</SectionLabel>
              <Box sx={{ display: 'flex', gap: 1 }}>
                {SERVER_TYPES.map((key) => (
                  <Box key={key} sx={{ flex: '1 1 0', minWidth: 0, position: 'relative' }}>
                    <TypeCard
                      dbKey={key}
                      isSelected={serverType === key}
                      onClick={() => {
                        setServerType(key);
                        if (!port) setPort(String(DB_TYPE_META[key].defaultPort ?? ''));
                      }}
                    />
                  </Box>
                ))}
              </Box>
            </Box>

            {/* Divider */}
            <Box sx={{ height: 1, bgcolor: dividerCol }} />

            {/* Host + Port */}
            <Box>
              <SectionLabel>Connection</SectionLabel>
              <Box sx={{ display: 'flex', gap: 1.5 }}>
                <TextField
                  label="Hostname / IP"
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  size="small"
                  fullWidth
                  placeholder={DB_TYPE_META[serverType].defaultHost ?? 'localhost'}
                  InputProps={{
                    startAdornment: (
                      <InputAdornment position="start">
                        {(() => {
                          const Icon = DB_TYPE_META[serverType].icon;
                          return <Icon size={17} />;
                        })()}
                      </InputAdornment>
                    ),
                  }}
                  sx={inputSx}
                />
                <TextField
                  label="Port"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                  size="small"
                  sx={{ width: 100, flexShrink: 0, ...inputSx }}
                  placeholder={String(DB_TYPE_META[serverType].defaultPort ?? '')}
                  type="number"
                />
              </Box>
            </Box>

            {/* Database name */}
            <TextField
              label="Database Name"
              value={dbName}
              onChange={(e) => setDbName(e.target.value)}
              size="small"
              fullWidth
              placeholder="my_database"
              sx={inputSx}
            />

            {/* Username + Password */}
            <Box>
              <SectionLabel>Credentials</SectionLabel>
              <Box sx={{ display: 'flex', gap: 1.5 }}>
                <TextField
                  label="Username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  size="small"
                  fullWidth
                  placeholder="admin"
                  sx={inputSx}
                />
                <TextField
                  label="Password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  size="small"
                  fullWidth
                  type={showPass ? 'text' : 'password'}
                  placeholder="••••••••"
                  InputProps={{
                    endAdornment: (
                      <InputAdornment position="end">
                        <IconButton
                          size="small"
                          onClick={() => setShowPass(!showPass)}
                          edge="end"
                          aria-label={showPass ? 'Hide password' : 'Show password'}
                          sx={{ mr: -0.5 }}
                        >
                          {showPass
                            ? <VisibilityOff sx={{ fontSize: 15 }} />
                            : <Visibility sx={{ fontSize: 15 }} />}
                        </IconButton>
                      </InputAdornment>
                    ),
                  }}
                  sx={inputSx}
                />
              </Box>
            </Box>

            {/* SSL toggle */}
            <Box
              sx={{
                display: 'flex', alignItems: 'center',
                px: 1.5, py: 1, borderRadius: '8px',
                border: '1px solid',
                borderColor: ssl
                  ? alpha(theme.palette.success.main, 0.4)
                  : dividerCol,
                bgcolor: ssl
                  ? alpha(theme.palette.success.main, isDark ? 0.08 : 0.04)
                  : 'transparent',
                transition: 'all 0.18s',
                cursor: 'pointer',
              }}
              onClick={() => setSsl(!ssl)}
            >
              <Lock sx={{ fontSize: 14, color: ssl ? 'success.main' : 'text.disabled', mr: 1 }} />
              <Box sx={{ flex: 1 }}>
                <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: ssl ? 'success.main' : 'text.primary', lineHeight: 1.3 }}>
                  Use SSL / TLS
                </Typography>
                <Typography sx={{ fontSize: 11, color: 'text.disabled' }}>
                  Encrypt the connection
                </Typography>
              </Box>
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    checked={ssl}
                    onChange={(e) => { e.stopPropagation(); setSsl(!ssl); }}
                    color="success"
                    inputProps={{ 'aria-label': 'Enable SSL/TLS' }}
                  />
                }
                label=""
                sx={{ mr: 0 }}
              />
            </Box>

            {/* Warning notice */}
            <Alert
              severity="warning"
              variant="outlined"
              icon={false}
              sx={{
                borderRadius: '8px',
                borderColor: alpha(theme.palette.warning.main, 0.3),
                bgcolor: alpha(theme.palette.warning.main, isDark ? 0.06 : 0.03),
                py: 0.75, px: 1.5,
                '& .MuiAlert-message': { fontSize: 11.5, color: 'text.secondary', p: 0 },
              }}
            >
              Server connectors require backend network access to the DB server. Credentials are encrypted at rest.
            </Alert>
          </Box>
        )}
      </Box>

      {/* ══════════════════ STICKY FOOTER ══════════════════════════════════ */}
      <Box
        sx={{
          px: 2.5, py: 1.75,
          display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 1,
          bgcolor: footerBg,
          borderTop: `1px solid ${dividerCol}`,
          flexShrink: 0,
        }}
      >
        {/* Cancel */}
        <Box
          component="button"
          disabled={loading}
          onClick={handleClose}
          sx={{
            px: 2, py: '7px',
            border: `1px solid ${dividerCol}`,
            borderRadius: '8px',
            bgcolor: 'transparent',
            color: 'text.secondary',
            fontSize: 13, fontWeight: 600,
            cursor: 'pointer',
            fontFamily: 'inherit',
            transition: 'all 0.15s',
            '&:hover': {
              bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.04)',
              color: 'text.primary',
            },
            '&:disabled': { opacity: 0.45, cursor: 'not-allowed' },
            '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}`, outlineOffset: 2 },
          }}
        >
          Cancel
        </Box>

        {/* Connect CTA */}
        <Box
          component="button"
          disabled={loading || !canSubmit}
          onClick={() => { if (!loading && canSubmit) handleSubmit(); }}
          sx={{
            px: 2.25, py: '7px',
            borderRadius: '8px',
            border: 'none',
            background: canSubmit
              ? `linear-gradient(135deg, ${theme.palette.primary.main} 0%, ${theme.palette.secondary?.main ?? theme.palette.primary.dark} 100%)`
              : isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.07)',
            color: canSubmit ? '#fff' : 'text.disabled',
            fontSize: 13, fontWeight: 700,
            cursor: loading || !canSubmit ? 'not-allowed' : 'pointer',
            fontFamily: 'inherit',
            display: 'flex', alignItems: 'center', gap: 0.75,
            transition: 'all 0.18s cubic-bezier(0.4, 0, 0.2, 1)',
            boxShadow: canSubmit ? `0 3px 12px ${alpha(theme.palette.primary.main, 0.35)}` : 'none',
            '&:hover:not(:disabled)': {
              boxShadow: `0 5px 18px ${alpha(theme.palette.primary.main, 0.5)}`,
              transform: 'translateY(-1px)',
            },
            '&:active:not(:disabled)': { transform: 'translateY(0)' },
            '&:disabled': { opacity: 1, cursor: 'not-allowed' },
            '&:focus-visible': { outline: `2px solid ${theme.palette.primary.main}`, outlineOffset: 2 },
          }}
        >
          {loading && <CircularProgress size={13} sx={{ color: '#fff' }} />}
          {loading ? 'Connecting…' : 'Connect'}
        </Box>
      </Box>
    </Dialog>
  );
}
