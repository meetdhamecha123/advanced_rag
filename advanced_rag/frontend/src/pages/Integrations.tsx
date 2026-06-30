/**
 * Integrations Page — Connect Google/Slack, browse MCP actions, view history.
 *
 * Three sections:
 *   1. Connected Accounts — OAuth status cards with connect/disconnect
 *   2. Available Actions — browseable list of all 47 MCP actions
 *   3. Execution History — recent workflow runs
 */

import { useState, useEffect, useCallback } from 'react';
import {
  Box,
  Typography,
  Paper,
  Button,
  Chip,
  Avatar,
  Alert,
  CircularProgress,
  Divider,
  alpha,
  Tooltip,
  IconButton,
  TextField,
  InputAdornment,
  Collapse,
  Stack,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  Google as GoogleIcon,
  LinkOff as DisconnectIcon,
  CheckCircle as ConnectedIcon,
  ErrorOutline as ExpiredIcon,
  Search as SearchIcon,
  ExpandMore as ExpandIcon,
  ExpandLess as CollapseIcon,
  Email as GmailIcon,
  Folder as DriveIcon,
  Description as DocsIcon,
  TableChart as SheetsIcon,
  Tag as SlackIcon,
  Security as SafetyIcon,
  PlayArrow as ExecuteIcon,
  Refresh as RefreshIcon,
} from '@mui/icons-material';
import {
  connectProvider,
  getConnectionStatus,
  disconnectProvider,
  listMCPActions,
  type ConnectionStatus,
  type MCPAction,
} from '@/api/integrations';


// ── Provider metadata ───────────────────────────────────────────────────────

const PROVIDERS = [
  {
    id: 'google',
    name: 'Google Workspace',
    description: 'Gmail, Drive, Docs, and Sheets',
    icon: GoogleIcon,
    color: '#4285F4',
    gradient: 'linear-gradient(135deg, #4285F4, #34A853)',
    services: ['Gmail', 'Drive', 'Docs', 'Sheets'],
  },
  {
    id: 'slack',
    name: 'Slack',
    description: 'Channels, messages, and team collaboration',
    icon: SlackIcon,
    color: '#4A154B',
    gradient: 'linear-gradient(135deg, #4A154B, #E01E5A)',
    services: ['Channels', 'Messages', 'Threads', 'Files'],
  },
];

const PROVIDER_ICONS: Record<string, React.ElementType> = {
  gmail: GmailIcon,
  drive: DriveIcon,
  docs: DocsIcon,
  sheets: SheetsIcon,
  slack: SlackIcon,
};

const SAFETY_COLORS: Record<string, { bg: string; text: string; label: string }> = {
  read_only:   { bg: '#E8F5E9', text: '#2E7D32', label: '🟢 Read Only' },
  write_safe:  { bg: '#FFF8E1', text: '#F57F17', label: '🟡 Safe Write' },
  write:       { bg: '#FFF3E0', text: '#E65100', label: '🟠 Write' },
  irreversible:{ bg: '#FFEBEE', text: '#C62828', label: '🔴 Irreversible' },
};


export default function Integrations() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  // State
  const [connections, setConnections] = useState<ConnectionStatus[]>([]);
  const [actions, setActions] = useState<MCPAction[]>([]);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedProvider, setExpandedProvider] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // ── Load data ─────────────────────────────────────────────────────────

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [connRes, actionsRes] = await Promise.all([
        getConnectionStatus(),
        listMCPActions(),
      ]);
      setConnections(connRes.data.connections);
      setActions(actionsRes.data.actions);
    } catch (err: any) {
      setError(err.message || 'Failed to load integration data');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Check URL params for OAuth callback status
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('status') === 'connected') {
      loadData(); // Refresh after OAuth callback
    }
  }, [loadData]);

  // ── Handlers ──────────────────────────────────────────────────────────

  const handleConnect = async (providerId: string) => {
    setConnecting(providerId);
    try {
      const res = await connectProvider(providerId);
      // Open consent URL in a new tab
      window.open(res.data.consent_url, '_blank', 'width=600,height=700');
    } catch (err: any) {
      setError(err.message);
    } finally {
      setConnecting(null);
    }
  };

  const handleDisconnect = async (providerId: string, userId: string) => {
    try {
      await disconnectProvider(providerId, userId);
      loadData();
    } catch (err: any) {
      setError(err.message);
    }
  };

  const isConnected = (providerId: string) => {
    if (providerId === 'google') {
      return connections.some((c) => c.provider === 'google' && c.connected);
    }
    return connections.some((c) => c.provider === providerId && c.connected);
  };

  const getConnection = (providerId: string) => {
    if (providerId === 'google') {
      return connections.find((c) => c.provider === 'google');
    }
    return connections.find((c) => c.provider === providerId);
  };

  // ── Filter actions ────────────────────────────────────────────────────

  const filteredActions = actions.filter(
    (a) =>
      !searchQuery ||
      a.action.toLowerCase().includes(searchQuery.toLowerCase()) ||
      a.provider.toLowerCase().includes(searchQuery.toLowerCase()) ||
      a.description.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const groupedActions = filteredActions.reduce(
    (acc, action) => {
      if (!acc[action.provider]) acc[action.provider] = [];
      acc[action.provider].push(action);
      return acc;
    },
    {} as Record<string, MCPAction[]>
  );

  // ── Render ────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '60vh' }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3, maxWidth: 1200, mx: 'auto' }}>
      {/* Header */}
      <Box sx={{ mb: 4 }}>
        <Typography variant="h4" fontWeight={700} sx={{ mb: 0.5 }}>
          Integrations
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Connect your accounts to enable AI-powered email, document, and messaging workflows.
        </Typography>
      </Box>

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* ═══ Section 1: Connected Accounts ═══ */}
      <Typography variant="h6" fontWeight={600} sx={{ mb: 2 }}>
        Connected Accounts
      </Typography>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2, mb: 4 }}>
        {PROVIDERS.map((provider) => {
          const connected = isConnected(provider.id);
          const conn = getConnection(provider.id);
          const ProviderIcon = provider.icon;

          return (
            <Paper
              key={provider.id}
              elevation={0}
              sx={{
                p: 2.5,
                borderRadius: 3,
                border: `1px solid ${connected
                  ? alpha(provider.color, 0.4)
                  : theme.palette.divider
                }`,
                bgcolor: connected
                  ? alpha(provider.color, isDark ? 0.08 : 0.04)
                  : theme.palette.background.paper,
                transition: 'all 0.2s ease',
                '&:hover': {
                  borderColor: alpha(provider.color, 0.6),
                  boxShadow: `0 4px 20px ${alpha(provider.color, 0.15)}`,
                },
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                  <Avatar
                    sx={{
                      width: 44,
                      height: 44,
                      background: provider.gradient,
                    }}
                  >
                    <ProviderIcon sx={{ color: '#fff', fontSize: 22 }} />
                  </Avatar>
                  <Box>
                    <Typography fontWeight={600} fontSize={15}>
                      {provider.name}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {provider.description}
                    </Typography>
                  </Box>
                </Box>

                {connected ? (
                  <Chip
                    icon={conn?.is_expired ? <ExpiredIcon /> : <ConnectedIcon />}
                    label={conn?.is_expired ? 'Expired' : 'Connected'}
                    size="small"
                    color={conn?.is_expired ? 'warning' : 'success'}
                    variant="outlined"
                  />
                ) : null}
              </Box>

              {/* Service chips */}
              <Box sx={{ display: 'flex', gap: 0.5, mt: 1.5, flexWrap: 'wrap' }}>
                {provider.services.map((s) => (
                  <Chip
                    key={s}
                    label={s}
                    size="small"
                    variant="outlined"
                    sx={{
                      fontSize: 11,
                      height: 22,
                      borderColor: alpha(provider.color, 0.3),
                      color: connected ? provider.color : theme.palette.text.disabled,
                    }}
                  />
                ))}
              </Box>

              {/* Email / Connect button */}
              <Box sx={{ mt: 2, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                {connected && conn ? (
                  <>
                    <Typography variant="caption" color="text.secondary">
                      {conn.email}
                    </Typography>
                    <Tooltip title="Disconnect">
                      <IconButton
                        size="small"
                        onClick={() => handleDisconnect(provider.id, conn.user_id)}
                        sx={{ color: theme.palette.error.main }}
                      >
                        <DisconnectIcon fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  </>
                ) : (
                  <Button
                    variant="contained"
                    size="small"
                    onClick={() => handleConnect(provider.id)}
                    disabled={connecting === provider.id}
                    startIcon={connecting === provider.id ? <CircularProgress size={16} /> : <ProviderIcon />}
                    sx={{
                      background: provider.gradient,
                      textTransform: 'none',
                      fontWeight: 600,
                      borderRadius: 2,
                      px: 2.5,
                      '&:hover': {
                        background: provider.gradient,
                        filter: 'brightness(1.1)',
                      },
                    }}
                  >
                    Connect {provider.name}
                  </Button>
                )}
              </Box>
            </Paper>
          );
        })}
      </Box>

      <Divider sx={{ my: 3 }} />

      {/* ═══ Section 2: Available Actions ═══ */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
        <Box>
          <Typography variant="h6" fontWeight={600}>
            Available Actions
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {actions.length} actions across {Object.keys(groupedActions).length} providers
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <TextField
            size="small"
            placeholder="Search actions..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon fontSize="small" />
                </InputAdornment>
              ),
            }}
            sx={{ width: 240 }}
          />
          <IconButton size="small" onClick={loadData}>
            <RefreshIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>

      <Stack spacing={1.5} sx={{ mb: 4 }}>
        {Object.entries(groupedActions).map(([providerName, providerActions]) => {
          const ProvIcon = PROVIDER_ICONS[providerName] || ExecuteIcon;
          const isExpanded = expandedProvider === providerName;

          return (
            <Paper
              key={providerName}
              elevation={0}
              sx={{
                borderRadius: 2,
                border: `1px solid ${theme.palette.divider}`,
                overflow: 'hidden',
              }}
            >
              {/* Provider header */}
              <Box
                onClick={() => setExpandedProvider(isExpanded ? null : providerName)}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  p: 1.5,
                  cursor: 'pointer',
                  '&:hover': { bgcolor: alpha(theme.palette.primary.main, 0.04) },
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                  <ProvIcon sx={{ fontSize: 20, color: theme.palette.primary.main }} />
                  <Typography fontWeight={600} fontSize={14} textTransform="capitalize">
                    {providerName}
                  </Typography>
                  <Chip
                    label={`${providerActions.length} actions`}
                    size="small"
                    sx={{ fontSize: 11, height: 20 }}
                  />
                </Box>
                {isExpanded ? <CollapseIcon /> : <ExpandIcon />}
              </Box>

              {/* Actions list */}
              <Collapse in={isExpanded}>
                <Divider />
                <Box sx={{ p: 1 }}>
                  {providerActions.map((action) => {
                    const safety = SAFETY_COLORS[action.safety] || SAFETY_COLORS.write;
                    return (
                      <Box
                        key={`${action.provider}-${action.action}`}
                        sx={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          p: 1,
                          borderRadius: 1.5,
                          '&:hover': {
                            bgcolor: alpha(theme.palette.primary.main, isDark ? 0.06 : 0.03),
                          },
                        }}
                      >
                        <Box sx={{ flex: 1 }}>
                          <Typography fontWeight={500} fontSize={13} fontFamily="monospace">
                            {action.action}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {action.description}
                          </Typography>
                        </Box>
                        <Chip
                          label={safety.label}
                          size="small"
                          sx={{
                            fontSize: 10,
                            height: 20,
                            bgcolor: isDark ? alpha(safety.bg, 0.15) : safety.bg,
                            color: safety.text,
                            fontWeight: 600,
                          }}
                        />
                      </Box>
                    );
                  })}
                </Box>
              </Collapse>
            </Paper>
          );
        })}
      </Stack>
    </Box>
  );
}
