/**
 * Login — the single gate in front of the app.
 *
 * Posts email + password to /auth/login, stores the returned JWT, and hands control to
 * the router. Tokens last 2 hours; there is no refresh, so an expired session simply
 * lands back here (the axios interceptor clears the token on any 401).
 */

import { useState, type FormEvent } from 'react';
import {
  Box, Typography, TextField, Button, Alert, CircularProgress, alpha,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { LoginRounded } from '@mui/icons-material';
import SynapseLogo from '@/components/common/SynapseLogo';
import { authApi, setToken } from '@/api/auth';

interface Props {
  onSuccess: () => void;
}

export default function Login({ onSuccess }: Props) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await authApi.login(email.trim(), password);
      setToken(res.access_token);
      onSuccess();
    } catch (err) {
      // The API returns one message for both wrong email and wrong password, on
      // purpose — telling them apart would reveal which half was correct.
      setError(err instanceof Error ? err.message : 'Sign in failed');
      setPassword('');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Box
      sx={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        p: 2,
        bgcolor: isDark ? '#0D1117' : '#F6F8FB',
        // A soft radial wash so the card reads as the focal point on both themes.
        backgroundImage: `radial-gradient(circle at 50% 0%, ${alpha(
          theme.palette.primary.main, isDark ? 0.16 : 0.1,
        )} 0%, transparent 60%)`,
      }}
    >
      <Box
        component="form"
        onSubmit={submit}
        sx={{
          width: '100%',
          maxWidth: 400,
          p: { xs: 3, sm: 4 },
          borderRadius: 4,
          bgcolor: isDark ? alpha('#fff', 0.04) : '#fff',
          border: `1px solid ${isDark ? alpha('#fff', 0.1) : alpha('#000', 0.08)}`,
          boxShadow: isDark ? 'none' : '0 12px 40px rgba(0,0,0,0.08)',
        }}
      >
        {/* Brand */}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 1.25, mb: 0.5 }}>
          <SynapseLogo size={30} title="Synapse" />
          <Typography sx={{ fontSize: '1.6rem', fontWeight: 700, letterSpacing: '-0.02em' }}>
            Synapse
          </Typography>
        </Box>
        <Typography
          variant="body2"
          align="center"
          sx={{ color: 'text.secondary', mb: 3.5 }}
        >
          Sign in to your workspace
        </Typography>

        {error && (
          <Alert severity="error" sx={{ mb: 2, borderRadius: 2 }} onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        <TextField
          label="Email"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          fullWidth
          required
          autoFocus
          autoComplete="username"
          disabled={busy}
          sx={{ mb: 2 }}
        />
        <TextField
          label="Password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          fullWidth
          required
          autoComplete="current-password"
          disabled={busy}
          sx={{ mb: 3 }}
        />

        <Button
          type="submit"
          variant="contained"
          fullWidth
          size="large"
          disabled={busy || !email.trim() || !password}
          startIcon={busy ? <CircularProgress size={16} color="inherit" /> : <LoginRounded />}
          sx={{ borderRadius: 2, py: 1.2, textTransform: 'none', fontWeight: 600, fontSize: '0.95rem' }}
        >
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>

        <Typography
          variant="caption"
          align="center"
          sx={{ display: 'block', mt: 2.5, color: 'text.disabled' }}
        >
          Sessions expire after 2 hours
        </Typography>
      </Box>
    </Box>
  );
}
