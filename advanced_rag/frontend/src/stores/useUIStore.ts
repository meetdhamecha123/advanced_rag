import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type PanelId = 'chat' | 'documents' | 'viewer' | null;

interface UIStore {
  mode: 'dark' | 'light';
  activePanelId: PanelId;         // which side-panel is open (null = collapsed)
  activeChatId: string | null;
  selectedDocIds: string[];

  toggleMode: () => void;
  setActivePanel: (id: PanelId) => void;
  togglePanel: (id: PanelId) => void; // click same icon → close, different → switch
  activeChatIdSet: (id: string | null) => void;
  setSelectedDocIds: (ids: string[]) => void;
  toggleDocId: (id: string) => void;

  // Legacy aliases (keep existing call sites working during migration)
  sidebarOpen: boolean;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  setActiveChatId: (id: string | null) => void;
}

export const useUIStore = create<UIStore>()(
  persist(
    (set, get) => ({
      mode: 'dark',
      activePanelId: null,
      activeChatId: null,
      selectedDocIds: [],

      toggleMode: () => set((s) => ({ mode: s.mode === 'dark' ? 'light' : 'dark' })),

      setActivePanel: (id) => set({ activePanelId: id }),

      togglePanel: (id) => set((s) => ({
        activePanelId: s.activePanelId === id ? null : id,
      })),

      activeChatIdSet: (id) => set({ activeChatId: id }),

      setSelectedDocIds: (ids) => set({ selectedDocIds: ids }),

      toggleDocId: (id) => set((s) => ({
        selectedDocIds: s.selectedDocIds.includes(id)
          ? s.selectedDocIds.filter(d => d !== id)
          : [...s.selectedDocIds, id],
      })),

      // ── Legacy aliases ──────────────────────────────────────────────
      get sidebarOpen() { return get().activePanelId !== null; },
      toggleSidebar: () => set((s) => ({
        activePanelId: s.activePanelId !== null ? null : 'chat',
      })),
      setSidebarOpen: (open) => set((s) => ({
        activePanelId: open ? (s.activePanelId ?? 'chat') : null,
      })),
      setActiveChatId: (id) => set({ activeChatId: id }),
    }),
    {
      name: 'rag-ui-store',
      partialize: (state) => ({ mode: state.mode }),
    }
  )
);
