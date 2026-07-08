/**
 * McpFailuresPanel — failure-pattern view for MCP tool executions (Settings module).
 *
 * Surfaces GET /mcp/failures: which tool/action/params/error keeps failing, plus a
 * per-action count — so the top real failures are visible instead of guessed at.
 */
import {
  Box, Card, CardContent, Typography, Chip, IconButton, Tooltip, alpha,
} from '@mui/material';
import {
  ReportProblemRounded, RefreshRounded, CheckCircleRounded,
} from '@mui/icons-material';
import { useQuery } from '@tanstack/react-query';
import { mcpApi } from '@/api/mcp';
import { useSectionStyles } from './sectionStyles';

function timeAgo(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso).getTime();
  if (Number.isNaN(d)) return '';
  const s = Math.max(0, Math.floor((Date.now() - d) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export default function McpFailuresPanel() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['mcp', 'failures'],
    queryFn: () => mcpApi.getFailures(50),
  });

  const failures = data?.failures ?? [];
  const summary = Object.entries(data?.summary ?? {});

  const monoSx = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.76rem' };

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <ReportProblemRounded sx={{ fontSize: 18, color: theme.palette.warning.main }} />
          MCP Tool Failures
          <Box sx={{ flexGrow: 1 }} />
          <Tooltip title="Refresh">
            <IconButton size="small" onClick={() => refetch()} disabled={isFetching}>
              <RefreshRounded fontSize="small" sx={{
                animation: isFetching ? 'spin 0.8s linear infinite' : 'none',
                '@keyframes spin': { to: { transform: 'rotate(360deg)' } },
              }} />
            </IconButton>
          </Tooltip>
        </Typography>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontSize: '0.8rem', lineHeight: 1.6 }}>
          Recent failed workspace actions (Gmail / Drive / Sheets / Slack), with the real error —
          so the top recurring failures are fixable instead of guessed at.
        </Typography>

        {isLoading ? (
          <Typography variant="caption" color="text.disabled">Loading…</Typography>
        ) : failures.length === 0 ? (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 2 }}>
            <CheckCircleRounded sx={{ fontSize: 18, color: theme.palette.success.main }} />
            <Typography variant="body2" color="text.secondary" sx={{ fontSize: '0.82rem' }}>
              No recent tool failures.
            </Typography>
          </Box>
        ) : (
          <>
            {/* Per-action count summary */}
            {summary.length > 0 && (
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mb: 2 }}>
                {summary.map(([key, count]) => (
                  <Chip
                    key={key} size="small"
                    label={`${key} ×${count}`}
                    sx={{
                      fontSize: '0.68rem', fontWeight: 700, height: 22,
                      bgcolor: alpha(theme.palette.warning.main, isDark ? 0.16 : 0.1),
                      color: theme.palette.warning.main,
                      border: `1px solid ${alpha(theme.palette.warning.main, 0.3)}`,
                    }}
                  />
                ))}
              </Box>
            )}

            {/* Failure rows */}
            <Box sx={{ border: `1px solid ${theme.palette.divider}`, borderRadius: '8px', overflow: 'hidden' }}>
              {failures.map((f, i) => (
                <Box key={f.execution_id + i} sx={{
                  px: 1.75, py: 1.25,
                  borderTop: i === 0 ? 'none' : `1px solid ${theme.palette.divider}`,
                }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                    <Typography sx={{ ...monoSx, fontWeight: 700, color: theme.palette.text.primary }}>
                      {f.provider ?? '?'}.{f.action ?? '?'}
                    </Typography>
                    <Box sx={{ flexGrow: 1 }} />
                    <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.68rem' }}>
                      {timeAgo(f.created_at)}
                    </Typography>
                  </Box>
                  {f.error && (
                    <Typography sx={{ ...monoSx, color: theme.palette.error.main, wordBreak: 'break-word', mb: f.prompt ? 0.5 : 0 }}>
                      {f.error}
                    </Typography>
                  )}
                  {f.prompt && (
                    <Typography variant="caption" color="text.disabled" sx={{ fontSize: '0.72rem', fontStyle: 'italic', wordBreak: 'break-word' }}>
                      “{f.prompt}”
                    </Typography>
                  )}
                </Box>
              ))}
            </Box>
          </>
        )}
      </CardContent>
    </Card>
  );
}
