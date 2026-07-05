import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';

export default defineConfig({
  plugins: [react()],

  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },

  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },

  // Pre-bundle the heavy deps at server start so Vite never meets a NEW dependency
  // mid-navigation — that triggers an on-the-fly re-optimize + FULL PAGE RELOAD, which
  // is the "app freezes / my click didn't register" jank when opening Agent/Database.
  optimizeDeps: {
    include: [
      'chart.js/auto',
      'framer-motion',
      'react-markdown',
      'remark-gfm',
      '@mui/material',
      '@mui/icons-material',
      '@tanstack/react-query',
      'echarts',
      'echarts-gl',
    ],
  },

  build: {
    outDir: 'dist',
    sourcemap: false,
    // Warn if any single chunk exceeds 600 KB (gzipped ~150 KB)
    chunkSizeWarningLimit: 600,

    rollupOptions: {
      output: {
        // ── Manual chunk splitting ─────────────────────────────────────────
        // Splits vendor code into stable hashed files for long-term caching.
        manualChunks(id: string) {
          // MUI (largest dep) — split into its own chunk
          if (id.includes('node_modules/@mui')) return 'mui';
          // Framer Motion — isolated so it doesn't bloat vendor chunk
          if (id.includes('node_modules/framer-motion')) return 'framer';
          // TanStack Query
          if (id.includes('node_modules/@tanstack')) return 'query';
          // React core + router
          if (
            id.includes('node_modules/react/') ||
            id.includes('node_modules/react-dom/') ||
            id.includes('node_modules/react-router')
          ) return 'vendor';
          // Markdown / highlight — rarely changes, benefit from caching
          if (
            id.includes('node_modules/react-markdown') ||
            id.includes('node_modules/remark') ||
            id.includes('node_modules/rehype') ||
            id.includes('node_modules/highlight.js')
          ) return 'markdown';
        },

        // Deterministic asset naming for cache busting
        assetFileNames: 'assets/[name]-[hash][extname]',
        chunkFileNames: 'assets/[name]-[hash].js',
        entryFileNames: 'assets/[name]-[hash].js',
      },
    },

    // Minification: Vite 8 uses oxc by default — fast & small, no config needed
  },
});
