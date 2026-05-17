/**
 * Workspace Store — state for the split-panel workspace layout.
 *
 * Manages:
 *  - Active document (opened in viewer)
 *  - Open tabs (VS Code style — multiple docs can be tabbed)
 *  - Selected document IDs (multi-doc chat context)
 *  - Selected text context
 *  - Citations from AI responses
 *  - Panel widths
 *  - Sidebar tab selection
 */

import { create } from 'zustand';
import type { DocumentMetadata } from '@/types/document';
import type { Citation } from '@/types/query';

export type SidebarTab = 'documents' | 'chats';

interface WorkspaceState {
  // Open tabs (VS Code style)
  openTabs: DocumentMetadata[];
  activeDocument: DocumentMetadata | null;
  openDocument: (doc: DocumentMetadata) => void;
  closeTab: (docId: string) => void;
  setActiveDocument: (doc: DocumentMetadata | null) => void;

  // Multi-document selection for chat context
  selectedDocIds: string[];
  toggleDocSelection: (id: string) => void;
  setSelectedDocIds: (ids: string[]) => void;
  clearDocSelection: () => void;

  // Text selection context (for "Ask AI about this")
  selectedText: string | null;
  setSelectedText: (text: string | null) => void;

  // Citations from the latest AI response (for inline linking)
  latestCitations: Citation[];
  setLatestCitations: (citations: Citation[]) => void;

  // Citation-driven scroll to page in the PDF viewer
  scrollToPage: number | null;
  setScrollToPage: (page: number | null) => void;

  // Sidebar tab
  sidebarTab: SidebarTab;
  setSidebarTab: (tab: SidebarTab) => void;

  // Chat panel visibility
  chatPanelOpen: boolean;
  toggleChatPanel: () => void;
  setChatPanelOpen: (open: boolean) => void;

  // Panel widths (persisted via resize handles)
  sidebarWidth: number;
  chatPanelWidth: number;
  setSidebarWidth: (w: number) => void;
  setChatPanelWidth: (w: number) => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  openTabs: [],
  activeDocument: null,

  openDocument: (doc) => set((s) => {
    const alreadyOpen = s.openTabs.some((t) => t.id === doc.id);
    return {
      activeDocument: doc,
      openTabs: alreadyOpen ? s.openTabs : [...s.openTabs, doc],
      selectedText: null,
    };
  }),

  closeTab: (docId) => set((s) => {
    const newTabs = s.openTabs.filter((t) => t.id !== docId);
    // If closing the active tab, switch to the last remaining tab (or null)
    const isActive = s.activeDocument?.id === docId;
    return {
      openTabs: newTabs,
      activeDocument: isActive ? (newTabs[newTabs.length - 1] ?? null) : s.activeDocument,
    };
  }),

  setActiveDocument: (doc) => set((s) => {
    if (!doc) return { activeDocument: null, selectedText: null };
    const alreadyOpen = s.openTabs.some((t) => t.id === doc.id);

    // Pre-warm the document being viewed (fire-and-forget)
    import('@/api/documents').then(({ documentsApi }) => {
      documentsApi.warm(doc.id).catch(() => {/* silent */});
    });

    return {
      activeDocument: doc,
      openTabs: alreadyOpen ? s.openTabs : [...s.openTabs, doc],
      selectedText: null,
    };
  }),

  selectedDocIds: [],
  toggleDocSelection: (id) => set((s) => {
    const isRemoving = s.selectedDocIds.includes(id);
    const newIds = isRemoving
      ? s.selectedDocIds.filter((d) => d !== id)
      : [...s.selectedDocIds, id];

    // Pre-warm newly selected document (fire-and-forget)
    if (!isRemoving) {
      import('@/api/documents').then(({ documentsApi }) => {
        documentsApi.warm(id).catch(() => {/* silent — best effort */});
      });
    }

    return { selectedDocIds: newIds };
  }),
  setSelectedDocIds: (ids) => {
    // Pre-warm all newly selected documents
    import('@/api/documents').then(({ documentsApi }) => {
      ids.forEach((id) => {
        documentsApi.warm(id).catch(() => {/* silent — best effort */});
      });
    });
    set({ selectedDocIds: ids });
  },
  clearDocSelection: () => set({ selectedDocIds: [] }),

  selectedText: null,
  setSelectedText: (text) => set({ selectedText: text }),

  latestCitations: [],
  setLatestCitations: (citations) => set({ latestCitations: citations }),

  scrollToPage: null,
  setScrollToPage: (page) => set({ scrollToPage: page }),

  sidebarTab: 'documents',
  setSidebarTab: (tab) => set({ sidebarTab: tab }),

  chatPanelOpen: true,
  toggleChatPanel: () => set((s) => ({ chatPanelOpen: !s.chatPanelOpen })),
  setChatPanelOpen: (open) => set({ chatPanelOpen: open }),

  sidebarWidth: 240,
  chatPanelWidth: 360,
  setSidebarWidth: (w) => set({ sidebarWidth: w }),
  setChatPanelWidth: (w) => set({ chatPanelWidth: w }),
}));
