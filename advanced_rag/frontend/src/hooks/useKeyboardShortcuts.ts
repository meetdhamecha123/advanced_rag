/**
 * useKeyboardShortcuts — global keyboard shortcut handler.
 *
 * Shortcuts:
 *   Ctrl+B  → Toggle sidebar
 *   Ctrl+N  → Navigate to /chat (new chat)
 *   Ctrl+D  → Navigate to /documents
 *   Ctrl+,  → Navigate to /settings
 *   ?       → Print shortcut help to console (dev only)
 */

import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useUIStore } from '@/stores/useUIStore';

export function useKeyboardShortcuts() {
  const navigate = useNavigate();
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      // Ignore if focus is inside an input / textarea / contenteditable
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
        toggleSidebar();
      } else if (ctrl && e.key === 'n') {
        e.preventDefault();
        navigate('/chat');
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
  }, [navigate, toggleSidebar]);
}
