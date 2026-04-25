import { create } from 'zustand';

export interface DocTab {
  id: string;       // document UUID
  name: string;     // display name
  mimeType: string; // e.g. "application/pdf"
}

interface DocViewerStore {
  openTabs: DocTab[];
  activeTabId: string | null;

  openTab:   (tab: DocTab) => void;
  closeTab:  (id: string)  => void;
  setActive: (id: string)  => void;
  closeAll:  ()            => void;
}

export const useDocViewerStore = create<DocViewerStore>((set) => ({
  openTabs:    [],
  activeTabId: null,

  openTab: (tab) =>
    set((s) => {
      // If already open, just activate
      if (s.openTabs.find((t) => t.id === tab.id)) {
        return { activeTabId: tab.id };
      }
      return { openTabs: [...s.openTabs, tab], activeTabId: tab.id };
    }),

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
