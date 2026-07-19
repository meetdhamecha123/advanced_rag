/**
 * useKeyboardShortcuts — global keyboard shortcut handler.
 *
 * Shortcuts:
 *   Ctrl+B  → Toggle side panel
 *   Ctrl+N  → Navigate to the Workspace
 *   Ctrl+D  → Navigate to /documents
 *   Ctrl+,  → Navigate to /settings
 */

import { useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useUIStore, type PanelId } from '@/stores/useUIStore';

const ROUTE_TO_PANEL: Record<string, PanelId> = {
  documents: 'documents',
};

export function useKeyboardShortcuts() {
  const navigate = useNavigate();
  const location = useLocation();
  const togglePanel = useUIStore((s) => s.togglePanel);
  const activePanelId = useUIStore((s) => s.activePanelId);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement;
      if (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable
      ) {
        return;
      }

      const ctrl = e.ctrlKey || e.metaKey;

      if (ctrl && e.key === 'b') {
        e.preventDefault();
        // Toggle the panel for the current route (if any).
        const basePath = location.pathname.split('/')[1] || '';
        const panelId = ROUTE_TO_PANEL[basePath] ?? activePanelId;
        if (panelId) togglePanel(panelId);
      } else if (ctrl && e.key === 'n') {
        e.preventDefault();
        navigate('/');
      } else if (ctrl && e.key === 'd') {
        e.preventDefault();
        navigate('/documents');
      } else if (ctrl && e.key === ',') {
        e.preventDefault();
        navigate('/settings');
      }
    }

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [navigate, location.pathname, togglePanel, activePanelId]);
}

