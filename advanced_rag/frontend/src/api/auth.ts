/**
 * Auth client — login, session check, and the token the rest of the app sends.
 *
 * The token lives in localStorage so a refresh doesn't sign you out. It expires
 * server-side after 2 hours regardless, and the axios interceptor clears it on any 401,
 * so a stale value can never leave the UI stuck in a signed-in-looking state.
 */

import { API_BASE } from './client';

const TOKEN_KEY = 'synapse-auth-token';

export const getToken = (): string =>
  (typeof localStorage !== 'undefined' && localStorage.getItem(TOKEN_KEY)) || '';

export const setToken = (token: string): void => {
  try { localStorage.setItem(TOKEN_KEY, token); } catch { /* private mode */ }
};

export const clearToken = (): void => {
  try { localStorage.removeItem(TOKEN_KEY); } catch { /* private mode */ }
};

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  email: string;
}

export const authApi = {
  /** Is login required on this deployment? Open endpoint — no token needed. */
  status: async (): Promise<{ auth_enabled: boolean }> => {
    const res = await fetch(`${API_BASE}/auth/status`);
    if (!res.ok) throw new Error('Could not reach the server');
    return res.json();
  },

  login: async (email: string, password: string): Promise<LoginResponse> => {
    const res = await fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.detail || 'Invalid email or password');
    }
    return res.json();
  },

  /** Validate the stored token. Returns false for missing/expired/invalid. */
  me: async (): Promise<boolean> => {
    const token = getToken();
    if (!token) return false;
    try {
      const res = await fetch(`${API_BASE}/auth/me`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      return res.ok;
    } catch {
      return false;
    }
  },

  logout: (): void => clearToken(),
};
