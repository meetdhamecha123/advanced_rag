import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';
// Shared secret for a PUBLICLY exposed backend (Cloudflare Tunnel + Amplify).
// Empty locally (the backend's gate is off), so local dev is unchanged.
export const API_KEY = import.meta.env.VITE_API_KEY || '';

const client = axios.create({
  baseURL: API_BASE,
  timeout: 120_000,
  headers: {
    'Content-Type': 'application/json',
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  },
});

/**
 * Auth headers for RAW `fetch()` calls.
 *
 * Only the axios instance above gets the key automatically; every hand-rolled
 * `fetch()` (SSE streams, multipart uploads) must spread this in, or it is rejected
 * with 401 "Invalid or missing API key" once the backend is publicly exposed. Locally
 * API_KEY is empty and the backend's gate is off, so this is a no-op.
 */
export const authHeaders = (): Record<string, string> =>
  API_KEY ? { 'X-API-Key': API_KEY } : {};

/**
 * Attach the key to a URL the BROWSER navigates to directly — an `<iframe src>`,
 * `<img src>`, `<a href>` download, or window.open.
 *
 * Those requests are plain navigations: they carry no custom headers, so the
 * `X-API-Key` used everywhere else is impossible. That is why the workspace PDF pane
 * rendered `{"detail":"Invalid or missing API key"}` on the deployed site while the
 * document list beside it loaded fine. The backend accepts `?api_key=` as an
 * equivalent to the header for exactly this case.
 *
 * Note this puts the key in the URL (browser history, server logs). That is acceptable
 * here because VITE_API_KEY is compiled into the client bundle and is therefore already
 * readable by anyone using the app — it gates casual public traffic, it is not a secret.
 */
export const withApiKey = (url: string): string => {
  if (!API_KEY) return url;
  return `${url}${url.includes('?') ? '&' : '?'}api_key=${encodeURIComponent(API_KEY)}`;
};

// ── Response interceptor: normalize errors ──────────────────────────────────
client.interceptors.response.use(
  (res) => res,
  (error) => {
    const data = error.response?.data;
    // Prefer message (has detected MIME type) over detail (generic text)
    const msg =
      data?.message ||
      data?.detail ||
      error.message ||
      'An unexpected error occurred';
    return Promise.reject(new Error(msg));
  },
);

export default client;
export { API_BASE };
