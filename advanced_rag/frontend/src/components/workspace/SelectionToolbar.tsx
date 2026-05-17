/**
 * SelectionToolbar — floating action bar that appears when text is selected
 * in the document viewer. Provides quick AI actions on the selected text.
 *
 * Usage: Wrap any text content area with <SelectionToolbar>.
 * It auto-detects mouseup + selection and positions itself near the selection.
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import { Box, Chip, Fade, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import {
  AutoAwesomeRounded,
  SummarizeRounded,
  MenuBookRounded,
} from '@mui/icons-material';
import { useWorkspaceStore } from '@/stores/useWorkspaceStore';

interface ToolbarAction {
  label: string;
  icon: React.ElementType;
  getPrompt: (text: string) => string;
}

const ACTIONS: ToolbarAction[] = [
  {
    label: 'Ask AI',
    icon: AutoAwesomeRounded,
    getPrompt: (text) => `Regarding this text: "${text}"\n\nExplain what this means and provide context.`,
  },
  {
    label: 'Summarize',
    icon: SummarizeRounded,
    getPrompt: (text) => `Summarize the following text concisely:\n\n"${text}"`,
  },
  {
    label: 'Explain',
    icon: MenuBookRounded,
    getPrompt: (text) => `Explain the following text in simple terms:\n\n"${text}"`,
  },
];

interface Props {
  children: React.ReactNode;
  onAction?: (prompt: string, selectedText: string) => void;
}

export default function SelectionToolbar({ children, onAction }: Props) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const containerRef = useRef<HTMLDivElement>(null);
  const setSelectedText = useWorkspaceStore((s) => s.setSelectedText);

  const [show, setShow] = useState(false);
  const [position, setPosition] = useState({ top: 0, left: 0 });
  const [currentText, setCurrentText] = useState('');

  const handleMouseUp = useCallback(() => {
    // Small delay to let the browser finalize the selection
    setTimeout(() => {
      const selection = window.getSelection();
      const text = selection?.toString().trim() ?? '';

      if (text.length < 3) {
        setShow(false);
        return;
      }

      // Get selection position relative to container
      const range = selection?.getRangeAt(0);
      const rect = range?.getBoundingClientRect();
      const containerRect = containerRef.current?.getBoundingClientRect();

      if (rect && containerRect) {
        setPosition({
          top: rect.top - containerRect.top - 40,
          left: rect.left - containerRect.left + rect.width / 2,
        });
        setCurrentText(text);
        setSelectedText(text);
        setShow(true);
      }
    }, 10);
  }, [setSelectedText]);

  // Hide toolbar on click outside or scroll
  useEffect(() => {
    const hide = () => setShow(false);
    document.addEventListener('mousedown', (e) => {
      // Don't hide if clicking the toolbar itself
      const target = e.target as HTMLElement;
      if (target.closest('[data-selection-toolbar]')) return;
      hide();
    });
    return () => document.removeEventListener('mousedown', hide);
  }, []);

  const handleAction = (action: ToolbarAction) => {
    const prompt = action.getPrompt(currentText);
    setSelectedText(currentText);
    onAction?.(prompt, currentText);
    setShow(false);
    window.getSelection()?.removeAllRanges();
  };

  return (
    <Box ref={containerRef} sx={{ position: 'relative' }} onMouseUp={handleMouseUp}>
      {children}

      {/* Floating toolbar */}
      <Fade in={show} timeout={150}>
        <Box
          data-selection-toolbar
          sx={{
            position: 'absolute',
            top: position.top,
            left: position.left,
            transform: 'translateX(-50%)',
            zIndex: 1000,
            display: 'flex', gap: 0.4,
            p: 0.4,
            borderRadius: '8px',
            bgcolor: isDark ? alpha('#1E293B', 0.97) : alpha('#FFFFFF', 0.98),
            boxShadow: isDark
              ? `0 4px 20px rgba(0,0,0,0.5), 0 0 0 1px rgba(255,255,255,0.08)`
              : `0 4px 20px rgba(0,0,0,0.12), 0 0 0 1px rgba(0,0,0,0.06)`,
            backdropFilter: 'blur(12px)',
            pointerEvents: show ? 'auto' : 'none',
          }}
        >
          {ACTIONS.map((action) => (
            <Chip
              key={action.label}
              icon={<action.icon sx={{ fontSize: '13px !important' }} />}
              label={action.label}
              size="small"
              onClick={() => handleAction(action)}
              sx={{
                height: 26, fontSize: '0.66rem', fontWeight: 600,
                bgcolor: 'transparent',
                color: theme.palette.text.secondary,
                cursor: 'pointer',
                '&:hover': {
                  bgcolor: alpha(theme.palette.primary.main, isDark ? 0.15 : 0.08),
                  color: theme.palette.primary.main,
                },
                '& .MuiChip-icon': { color: 'inherit' },
                transition: 'all 0.12s',
              }}
            />
          ))}
        </Box>
      </Fade>
    </Box>
  );
}
