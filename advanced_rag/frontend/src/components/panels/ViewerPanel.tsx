/**
 * ViewerPanel — side panel content when Viewer icon is active.
 * Mirrors the file explorer from the Viewer page.
 */

import { Box, Typography, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  DescriptionOutlined as DocIcon,
  FolderOpenRounded,
  Circle,
} from '@mui/icons-material';
import { useDocuments } from '@/hooks/useDocuments';
import { useDocViewerStore } from '@/stores/useDocViewerStore';

export default function ViewerPanel() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const { data: docsData } = useDocuments(1, 100, 'indexed');
  const docs = docsData?.documents ?? [];

  const activeTabId = useDocViewerStore((s) => s.activeTabId);
  const openTab = useDocViewerStore((s) => s.openTab);

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Header */}
      <Box sx={{ px: 1.5, pt: 1.5, pb: 1 }}>
        <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: theme.palette.text.disabled }}>
          Explorer
        </Typography>
      </Box>

      {/* File list */}
      <Box sx={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', px: 0.5 }}>
        {docs.length === 0 ? (
          <Box sx={{ py: 4, textAlign: 'center' }}>
            <FolderOpenRounded sx={{ fontSize: 28, color: theme.palette.text.disabled, mb: 1 }} />
            <Typography sx={{ fontSize: '0.72rem', color: theme.palette.text.disabled }}>
              No indexed files
            </Typography>
          </Box>
        ) : (
          <>
            <Typography sx={{ px: 1.25, py: 0.5, fontSize: '0.62rem', fontWeight: 700, color: theme.palette.primary.main, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
              Ready · {docs.length}
            </Typography>
            {docs.map((doc) => {
              const isActive = doc.id === activeTabId;
              return (
                <Box
                  key={doc.id}
                  onClick={() => openTab({ id: doc.id, name: doc.name, mimeType: doc.mime_type ?? 'application/octet-stream' })}
                  sx={{
                    display: 'flex', alignItems: 'center', gap: 1,
                    px: 1.25, py: 0.5, mx: 0.5, mb: 0.15,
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
                  <DocIcon sx={{ fontSize: 14, color: isActive ? theme.palette.primary.main : theme.palette.text.disabled, flexShrink: 0 }} />
                  <Typography sx={{
                    flex: 1, fontSize: '0.72rem',
                    fontWeight: isActive ? 600 : 400,
                    color: isActive ? theme.palette.text.primary : theme.palette.text.secondary,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  }}>
                    {doc.name}
                  </Typography>
                  <Circle sx={{ fontSize: 6, color: theme.palette.primary.main, flexShrink: 0 }} />
                </Box>
              );
            })}
          </>
        )}
      </Box>

      {/* Footer */}
      {docs.length > 0 && (
        <Box sx={{ px: 1.5, py: 1, borderTop: `1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'}` }}>
          <Typography sx={{ fontSize: '0.6rem', color: theme.palette.text.disabled }}>
            {docs.length} document{docs.length !== 1 ? 's' : ''} · {docs.length} indexed
          </Typography>
        </Box>
      )}
    </Box>
  );
}
