import { create } from 'zustand';

export interface DocTab {
  id: string;       // document UUID
  name: string;     // display name
  mimeType: string; // e.g. "application/pdf"
}

export interface JumpTarget {
  docId: string;
  page: number | null;
  highlight: string;   // the cited passage to surface
}

interface DocViewerStore {
  openTabs: DocTab[];
  activeTabId: string | null;
  jump: JumpTarget | null;

  openTab:   (tab: DocTab) => void;
  closeTab:  (id: string)  => void;
  setActive: (id: string)  => void;
  closeAll:  ()            => void;

  // Open a tab and jump to a cited page/passage (used by citation cards).
  requestJump: (tab: DocTab, page: number | null, highlight: string) => void;
  clearJump:   () => void;
}

export const useDocViewerStore = create<DocViewerStore>((set) => ({
  openTabs:    [],
  activeTabId: null,
  jump:        null,

  openTab: (tab) =>
    set((s) => {
      // If already open, just activate
      if (s.openTabs.find((t) => t.id === tab.id)) {
        return { activeTabId: tab.id };
      }
      return { openTabs: [...s.openTabs, tab], activeTabId: tab.id };
    }),

  requestJump: (tab, page, highlight) =>
    set((s) => {
      const tabs = s.openTabs.find((t) => t.id === tab.id)
        ? s.openTabs
        : [...s.openTabs, tab];
      return { openTabs: tabs, activeTabId: tab.id, jump: { docId: tab.id, page, highlight } };
    }),

  clearJump: () => set({ jump: null }),

  closeTab: (id) =>
    set((s) => {
      const remaining = s.openTabs.filter((t) => t.id !== id);
      let nextActive = s.activeTabId;
      if (s.activeTabId === id) {
        const idx = s.openTabs.findIndex((t) => t.id === id);
        nextActive = remaining[Math.min(idx, remaining.length - 1)]?.id ?? null;
      }
      return { openTabs: remaining, activeTabId: nextActive };
    }),

  setActive: (id) => set({ activeTabId: id }),

  closeAll: () => set({ openTabs: [], activeTabId: null }),
}));
