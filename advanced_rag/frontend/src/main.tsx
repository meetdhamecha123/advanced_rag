import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './index.css';

// ── Public-deployment auth ──────────────────────────────────────────────────
// Streaming calls (SSE via fetch) bypass the axios client, so patch fetch ONCE
// here to attach the shared key to same-API requests. No-op when VITE_API_KEY is
// unset (local dev), so nothing changes locally.
const API_KEY = import.meta.env.VITE_API_KEY || '';
const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';
if (API_KEY) {
  const nativeFetch = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    if (url.startsWith(API_BASE) || url.includes('/api/v1')) {
      const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
      if (!headers.has('X-API-Key')) headers.set('X-API-Key', API_KEY);
      return nativeFetch(input, { ...init, headers });
    }
    return nativeFetch(input, init);
  };
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
