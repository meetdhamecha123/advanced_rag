/**
 * Database — Premium SaaS-grade workspace layout.
 * Inspired by Linear, Supabase, Vercel, Raycast.
 *
 * Layout: LEFT sidebar (240px) | CENTER data grid (flex) | RIGHT AI/SQL panel (resizable)
 */

import { useState, useRef, useCallback } from 'react';
import { Box, Typography, alpha, useMediaQuery, IconButton, Tooltip, Chip } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { motion } from 'framer-motion';
import {
  PanelLeftClose, PanelLeftOpen, MessageSquare, Code2, ChevronRight,
} from 'lucide-react';
import ConnectionList from '@/components/database/ConnectionList';
import DataGrid from '@/components/database/DataGrid';
import QueryPanel from '@/components/database/QueryPanel';
import DatabaseChat from '@/components/database/DatabaseChat';
import ConnectionDialog from '@/components/database/ConnectionDialog';
import { useDatabaseStore } from '@/stores/useDatabaseStore';
import { getDbMeta } from '@/components/database/dbTypesMeta';

const LEFT_W = 240;
const RIGHT_MIN_W = 300;
const RIGHT_MAX_W = 680;
const RIGHT_DEFAULT_W = 420;

export default function Database() {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const isMobile = useMediaQuery(theme.breakpoints.down('lg'));

  const {
    activeConnectionId, schemas, selectedConnectionIds,
    rightPanelMode, setRightPanelMode,
  } = useDatabaseStore();

  const [showLeft, setShowLeft] = useState(true);
  const [showRight, setShowRight] = useState(!isMobile);
  const [rightW, setRightW] = useState(RIGHT_DEFAULT_W);

  const dragging = useRef(false);
  const dragX0 = useRef(0);
  const dragW0 = useRef(RIGHT_DEFAULT_W);

  const onDragStart = useCallback((e: React.MouseEvent) => {
    dragging.current = true;
    dragX0.current = e.clientX;
    dragW0.current = rightW;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const onMove = (ev: MouseEvent) => {
      if (!dragging.current) return;
      const delta = dragX0.current - ev.clientX;
      setRightW(Math.min(RIGHT_MAX_W, Math.max(RIGHT_MIN_W, dragW0.current + delta)));
    };
    const onUp = () => {
      dragging.current = false;
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  }, [rightW]);

  const schema = activeConnectionId ? schemas[activeConnectionId] : null;
  const meta = schema?.connector_type ? getDbMeta(schema.connector_type) : null;

  const surface = isDark ? '#0D1117' : '#FFFFFF';
  const surfaceElevated = isDark ? '#161B22' : '#F6F8FA';
  const border = isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.08)';

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.2 }}
      style={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden', background: surface }}
    >
      {/* ── Top Bar ─────────────────────────────────────────────────────────── */}
      <Box
        component="header"
        role="banner"
        sx={{
          height: 44, px: 1.5,
          display: 'flex', alignItems: 'center', gap: 1,
          borderBottom: `1px solid ${border}`,
          bgcolor: surfaceElevated, flexShrink: 0,
          backdropFilter: 'blur(12px)',
        }}
      >
        {/* Left: Toggle + Title */}
        <Tooltip title={showLeft ? 'Hide sidebar' : 'Show sidebar'} arrow placement="bottom">
          <IconButton
            size="small" onClick={() => setShowLeft(!showLeft)}
            aria-label={showLeft ? 'Collapse sidebar' : 'Expand sidebar'}
            sx={{
              p: 0.6, borderRadius: 1, color: 'text.disabled',
              '&:hover': { bgcolor: alpha(theme.palette.text.primary, 0.06), color: 'text.primary' },
              transition: 'all 0.15s',
            }}
          >
            {showLeft
              ? <PanelLeftClose size={15} />
              : <PanelLeftOpen size={15} />
            }
          </IconButton>
        </Tooltip>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Box sx={{
            width: 22, height: 22, borderRadius: '6px',
            background: `linear-gradient(135deg, ${theme.palette.primary.main}, ${theme.palette.secondary.main})`,
            display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11,
            boxShadow: `0 1px 4px ${alpha(theme.palette.primary.main, 0.3)}`,
          }}>
            🦆
          </Box>
          <Typography variant="body2" fontWeight={600} sx={{ fontSize: 13, color: 'text.primary' }}>
            Database
          </Typography>
          {meta && (
            <>
              <ChevronRight size={12} style={{ color: 'var(--mui-palette-text-disabled)', opacity: 0.5 }} />
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                {(() => { const Icon = meta.icon; return <Icon size={12} />; })()}
                <Typography variant="caption" sx={{ fontSize: 11, color: alpha(meta.color, 0.9), fontWeight: 500 }}>
                  {meta.label}
                </Typography>
              </Box>
            </>
          )}
        </Box>

        <Box sx={{ flex: 1 }} />

        {/* Status chips */}
        {selectedConnectionIds.length > 0 && (
          <Chip
            label={`${selectedConnectionIds.length} active`}
            size="small"
            sx={{
              height: 20, fontSize: 10, fontWeight: 600,
              bgcolor: alpha('#22C55E', 0.12), color: '#22C55E',
              border: `1px solid ${alpha('#22C55E', 0.2)}`,
              '& .MuiChip-label': { px: 1 },
            }}
          />
        )}

        {/* Right panel toggle — chat vs sql */}
        <Box sx={{
          display: 'flex', alignItems: 'center', gap: 0.25,
          p: 0.4, borderRadius: 1.5,
          bgcolor: isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)',
          border: `1px solid ${border}`,
        }}>
          {[
            { value: 'chat', icon: <MessageSquare size={13} />, label: 'Chat' },
            { value: 'sql', icon: <Code2 size={13} />, label: 'SQL' },
          ].map(({ value, icon, label }) => {
            const isActive = rightPanelMode === value;
            return (
              <Box
                key={value}
                role="button"
                tabIndex={0}
                aria-pressed={isActive}
                onClick={() => { setRightPanelMode(value as 'chat' | 'sql'); setShowRight(true); }}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { setRightPanelMode(value as 'chat' | 'sql'); setShowRight(true); } }}
                sx={{
                  display: 'flex', alignItems: 'center', gap: 0.5,
                  px: 1, py: 0.4, borderRadius: 1, cursor: 'pointer',
                  transition: 'all 0.15s',
                  bgcolor: isActive
                    ? isDark ? 'rgba(255,255,255,0.1)' : '#FFFFFF'
                    : 'transparent',
                  boxShadow: isActive ? '0 1px 3px rgba(0,0,0,0.12)' : 'none',
                  color: isActive ? 'text.primary' : 'text.disabled',
                  '&:hover': { color: 'text.primary' },
                  outline: 'none',
                  '&:focus-visible': { boxShadow: `0 0 0 2px ${theme.palette.primary.main}` },
                }}
              >
                {icon}
                <Typography variant="caption" fontWeight={isActive ? 600 : 500} sx={{ fontSize: 11 }}>
                  {label}
                </Typography>
              </Box>
            );
          })}
        </Box>

        <Tooltip title={showRight ? 'Hide panel' : 'Show panel'} arrow>
          <IconButton
            size="small"
            onClick={() => setShowRight(!showRight)}
            aria-label={showRight ? 'Hide right panel' : 'Show right panel'}
            sx={{
              p: 0.6, borderRadius: 1, color: 'text.disabled',
              '&:hover': { bgcolor: alpha(theme.palette.text.primary, 0.06), color: 'text.primary' },
            }}
          >
            <PanelLeftClose size={15} style={{ transform: 'scaleX(-1)' }} />
          </IconButton>
        </Tooltip>
      </Box>

      {/* ── 3-Panel Body ──────────────────────────────────────────────────── */}
      <Box sx={{ flex: 1, display: 'flex', minHeight: 0, overflow: 'hidden' }}>

        {/* LEFT — Connections sidebar */}
        {showLeft && (
          <Box
            component="nav"
            aria-label="Database connections"
            sx={{
              width: LEFT_W, flexShrink: 0,
              display: 'flex', flexDirection: 'column',
              borderRight: `1px solid ${border}`,
              bgcolor: surfaceElevated,
              overflow: 'hidden',
            }}
          >
            <ConnectionList />
          </Box>
        )}

        {/* CENTER — Data viewer */}
        <Box
          component="main"
          sx={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden', bgcolor: surface }}
        >
          <DataGrid />
        </Box>

        {/* RIGHT — AI Chat / SQL Panel */}
        {showRight && !isMobile && (
          <>
            {/* Drag resizer */}
            <Box
              role="separator"
              aria-label="Resize panel"
              aria-orientation="vertical"
              tabIndex={0}
              onMouseDown={onDragStart}
              onKeyDown={(e) => {
                if (e.key === 'ArrowLeft') setRightW(w => Math.min(RIGHT_MAX_W, w + 20));
                if (e.key === 'ArrowRight') setRightW(w => Math.max(RIGHT_MIN_W, w - 20));
              }}
              sx={{
                width: 5, flexShrink: 0, cursor: 'col-resize',
                borderLeft: `1px solid ${border}`,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                transition: 'background 0.15s, border-color 0.15s',
                '&:hover, &:focus-visible': {
                  bgcolor: alpha(theme.palette.primary.main, 0.1),
                  borderColor: alpha(theme.palette.primary.main, 0.3),
                  outline: 'none',
                },
                '&:active': { bgcolor: alpha(theme.palette.primary.main, 0.18) },
              }}
            >
              <Box sx={{ width: 2, height: 24, borderRadius: 1, bgcolor: isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.1)' }} />
            </Box>

            <Box
              component="aside"
              aria-label={rightPanelMode === 'chat' ? 'AI chat panel' : 'SQL query panel'}
              sx={{
                width: rightW, flexShrink: 0,
                display: 'flex', flexDirection: 'column',
                bgcolor: surfaceElevated,
                overflow: 'hidden',
              }}
            >
              {rightPanelMode === 'chat' ? <DatabaseChat /> : <QueryPanel />}
            </Box>
          </>
        )}
      </Box>

      <ConnectionDialog />
    </motion.div>
  );
}
