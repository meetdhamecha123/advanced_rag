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
