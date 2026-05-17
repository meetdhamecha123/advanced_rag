/**
 * DocsPanel — side panel content when Documents icon is active.
 * Shows: upload shortcut + document list with status badges.
 */

import { Box, Typography, Button, Chip, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  CloudUploadOutlined,
  DescriptionOutlined as DocIcon,
  CheckCircleOutlined,
  HourglassTopRounded,
  ErrorOutlineRounded,
} from '@mui/icons-material';
import { useNavigate, useLocation } from 'react-router-dom';
import { useDocuments } from '@/hooks/useDocuments';

const STATUS_ICON: Record<string, React.ElementType> = {
  indexed: CheckCircleOutlined,
  processing: HourglassTopRounded,
  pending: HourglassTopRounded,
  failed: ErrorOutlineRounded,
};

const STATUS_COLOR: Record<string, string> = {
  indexed: '#10B981',
  processing: '#F59E0B',
  pending: '#F59E0B',
  failed: '#EF4444',
};

export default function DocsPanel() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const navigate = useNavigate();
  const location = useLocation();

  const { data: docsData } = useDocuments(1, 100);
  const docs = docsData?.documents ?? [];

  const handleDocClick = (id: string) => {
    navigate(`/documents/${id}`);
  };

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Header */}
      <Box sx={{ px: 1.5, pt: 1.5, pb: 1 }}>
        <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: theme.palette.text.disabled, mb: 1 }}>
          Documents
        </Typography>
        <Button
          fullWidth variant="outlined" size="small"
          startIcon={<CloudUploadOutlined sx={{ fontSize: 14 }} />}
          onClick={() => { if (!location.pathname.startsWith('/documents')) navigate('/documents'); }}
          sx={{
            borderRadius: '6px', py: 0.6, fontSize: '0.72rem', fontWeight: 600,
            borderColor: theme.palette.divider,
            color: theme.palette.text.secondary,
            '&:hover': { borderColor: theme.palette.primary.main, color: theme.palette.primary.main },
          }}
        >
          Upload / Manage
        </Button>
      </Box>

      {/* Document list */}
      <Box sx={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', px: 0.5, pb: 1 }}>
        {docs.length === 0 ? (
          <Box sx={{ py: 4, textAlign: 'center' }}>
            <DocIcon sx={{ fontSize: 28, color: theme.palette.text.disabled, mb: 1 }} />
            <Typography sx={{ fontSize: '0.72rem', color: theme.palette.text.disabled }}>
              No documents yet
            </Typography>
          </Box>
        ) : (
          docs.map((doc) => {
            const statusColor = STATUS_COLOR[doc.status] ?? theme.palette.text.disabled;
            const StatusIcon = STATUS_ICON[doc.status] ?? DocIcon;
            const isActive = location.pathname === `/documents/${doc.id}`;

            return (
              <Box
                key={doc.id}
                onClick={() => handleDocClick(doc.id)}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 1,
                  px: 1.25, py: 0.55, mx: 0.5, mb: 0.25,
                  borderRadius: '6px', cursor: 'pointer',
                  bgcolor: isActive
                    ? alpha(theme.palette.primary.main, isDark ? 0.12 : 0.07)
                    : 'transparent',
                  transition: 'all 0.12s',
                  '&:hover': {
                    bgcolor: isDark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.03)',
                  },
                }}
              >
                <DocIcon sx={{ fontSize: 14, color: theme.palette.text.disabled, flexShrink: 0 }} />
                <Typography sx={{
                  flex: 1, fontSize: '0.72rem',
                  color: theme.palette.text.secondary,
                  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                }}>
                  {doc.name}
                </Typography>
                <StatusIcon sx={{ fontSize: 12, color: statusColor, flexShrink: 0 }} />
              </Box>
            );
          })
        )}
      </Box>

      {/* Footer stats */}
      {docs.length > 0 && (
        <Box sx={{ px: 1.5, py: 1, borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}` }}>
          <Typography sx={{ fontSize: '0.6rem', color: theme.palette.text.disabled }}>
            {docs.length} document{docs.length !== 1 ? 's' : ''} · {docs.filter(d => d.status === 'indexed').length} indexed
          </Typography>
        </Box>
      )}
    </Box>
  );
}
