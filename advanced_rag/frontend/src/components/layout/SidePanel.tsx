/**
 * SidePanel — 240px collapsible panel that shows contextual content
 * based on the active icon in the ActivityBar.
 *
 * Slides in/out with a smooth animation.
 */

import { Box, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { useUIStore } from '@/stores/useUIStore';
import ChatPanel from '@/components/panels/ChatPanel';

const SIDE_PANEL_WIDTH = 240;

const PANEL_CONTENT: Record<string, React.ComponentType> = {
  chat: ChatPanel,
};

export { SIDE_PANEL_WIDTH };

export default function SidePanel() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const activePanelId = useUIStore((s) => s.activePanelId);

  const isOpen = activePanelId !== null;
  const PanelContent = activePanelId ? PANEL_CONTENT[activePanelId] : null;

  const bg = isDark ? '#0D1117' : '#F5F7FA';
  const borderColor = isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)';

  return (
    <Box
      sx={{
        width: isOpen ? SIDE_PANEL_WIDTH : 0,
        flexShrink: 0,
        height: '100%',
        overflow: 'hidden',
        bgcolor: bg,
        borderRight: isOpen ? `1px solid ${borderColor}` : 'none',
        transition: 'width 0.22s cubic-bezier(0.4, 0, 0.2, 1)',
      }}
    >
      {/* Inner container — always full width so content doesn't reflow during animation */}
      <Box
        sx={{
          width: SIDE_PANEL_WIDTH,
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          opacity: isOpen ? 1 : 0,
          transition: 'opacity 0.18s ease',
          transitionDelay: isOpen ? '0.08s' : '0s',
        }}
      >
        {PanelContent && <PanelContent />}
      </Box>
    </Box>
  );
}
