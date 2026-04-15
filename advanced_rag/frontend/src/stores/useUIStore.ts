import { create } from 'zustand';
import { persist } from 'zustand/middleware';

interface UIStore {
  mode: 'dark' | 'light';
  sidebarOpen: boolean;
  activeChatId: string | null;
  selectedDocIds: string[];
  toggleMode: () => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  setActiveChatId: (id: string | null) => void;
  setSelectedDocIds: (ids: string[]) => void;
  toggleDocId: (id: string) => void;
}

export const useUIStore = create<UIStore>()(
  persist(
    (set) => ({
      mode: 'dark',
      sidebarOpen: true,
      activeChatId: null,
      selectedDocIds: [],
      toggleMode: () => set((s) => ({ mode: s.mode === 'dark' ? 'light' : 'dark' })),
      toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
      setSidebarOpen: (open) => set({ sidebarOpen: open }),
      setActiveChatId: (id) => set({ activeChatId: id }),
      setSelectedDocIds: (ids) => set({ selectedDocIds: ids }),
      toggleDocId: (id) => set((s) => ({
        selectedDocIds: s.selectedDocIds.includes(id)
          ? s.selectedDocIds.filter(d => d !== id)
          : [...s.selectedDocIds, id]
      })),
    }),
    {
      name: 'rag-ui-store',
      // Only persist the theme mode, not sidebar or chat state
      partialize: (state) => ({ mode: state.mode }),
    }
  )
);
