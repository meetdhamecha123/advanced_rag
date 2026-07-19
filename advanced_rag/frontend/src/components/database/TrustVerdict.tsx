/**
 * TrustVerdict — the verify-before-answer headline.
 *
 * Renders the ✅/⚠️/❌ verdict as the FIRST thing above the prose answer, lists
 * the checks that ran (reconciliation, completeness), and lets the user expand
 * the exact offending rows behind any caveat ("Show the rows").
 *
 * This is the product's differentiator surfaced in one glance: it tells the user
 * not just the answer, but whether to believe it.
 */

import { useState } from 'react';
import { Box, Typography, Collapse, Button, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { ShieldCheck, ShieldAlert, ShieldX, ChevronDown, ChevronUp, Table2 } from 'lucide-react';
import type { TrustReport, TrustCheck, TrustRows } from '@/stores/useDatabaseStore';

const STYLE = {
  verified: { color: '#10B981', Icon: ShieldCheck, label: 'Verified' },
  caveats: { color: '#F59E0B', Icon: ShieldAlert, label: 'Verified with caveats' },
  distrust: { color: '#EF4444', Icon: ShieldX, label: "Don't trust this yet" },
} as const;

const DOT = { pass: '#10B981', warn: '#F59E0B', fail: '#EF4444' } as const;

function RowsTable({ rows }: { rows: TrustRows }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const border = isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.1)';
  return (
    <Box sx={{ overflowX: 'auto', mt: 0.75, borderRadius: '8px', border: `1px solid ${border}` }}>
      <Box component="table" sx={{ borderCollapse: 'collapse', width: '100%', fontSize: 12 }}>
        <Box component="thead">
          <Box component="tr">
            {rows.columns.map((c) => (
              <Box component="th" key={c} sx={{
                textAlign: 'left', px: 1, py: 0.6, fontWeight: 700, whiteSpace: 'nowrap',
                bgcolor: isDark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.03)',
                borderBottom: `1px solid ${border}`,
              }}>{c}</Box>
            ))}
          </Box>
        </Box>
        <Box component="tbody">
          {rows.rows.map((r, i) => (
            <Box component="tr" key={i}>
              {r.map((cell, j) => (
                <Box component="td" key={j} sx={{
                  px: 1, py: 0.5, whiteSpace: 'nowrap',
                  borderBottom: i < rows.rows.length - 1 ? `1px solid ${alpha(border, 0.6)}` : 'none',
                  fontFamily: 'monospace',
                }}>{cell === null || cell === undefined ? 'NULL' : String(cell)}</Box>
              ))}
            </Box>
          ))}
        </Box>
      </Box>
    </Box>
  );
}

function CheckRow({ check }: { check: TrustCheck }) {
  const [open, setOpen] = useState(false);
  const hasRows = !!check.rows && check.rows.rows.length > 0;
  return (
    <Box sx={{ display: 'flex', gap: 1, alignItems: 'flex-start' }}>
      <Box sx={{ width: 7, height: 7, borderRadius: '50%', mt: '6px', flexShrink: 0, bgcolor: DOT[check.status] }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="caption" sx={{ fontSize: 12.5, lineHeight: 1.5, display: 'block' }}>
          {check.reason}
        </Typography>
        {hasRows && (
          <>
            <Button
              size="small"
              onClick={() => setOpen((v) => !v)}
              startIcon={<Table2 size={13} />}
              endIcon={open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              sx={{
                mt: 0.4, px: 0.8, py: 0.1, minWidth: 0, textTransform: 'none',
                fontSize: 11.5, fontWeight: 600, color: 'text.secondary',
              }}
            >
              {open ? 'Hide rows' : `Show the ${check.rows!.rows.length} row${check.rows!.rows.length === 1 ? '' : 's'}`}
            </Button>
            <Collapse in={open} unmountOnExit>
              <RowsTable rows={check.rows!} />
            </Collapse>
          </>
        )}
      </Box>
    </Box>
  );
}

export default function TrustVerdict({ report }: { report: TrustReport }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const s = STYLE[report.verdict] ?? STYLE.caveats;
  const { Icon } = s;
  // Strip the emoji-label prefix from the backend headline — the icon carries it.
  const detail = report.headline.includes(' — ') ? report.headline.split(' — ').slice(1).join(' — ') : '';

  return (
    <Box sx={{
      my: 1, borderRadius: '10px', overflow: 'hidden',
      border: `1px solid ${alpha(s.color, 0.35)}`,
      bgcolor: alpha(s.color, isDark ? 0.08 : 0.06),
    }}>
      {/* Verdict header */}
      <Box sx={{
        display: 'flex', alignItems: 'center', gap: 1, px: 1.25, py: 0.9,
        borderBottom: report.checks.length ? `1px solid ${alpha(s.color, 0.2)}` : 'none',
      }}>
        <Icon size={18} style={{ color: s.color, flexShrink: 0 }} />
        <Box sx={{ minWidth: 0 }}>
          <Typography sx={{ fontSize: 13.5, fontWeight: 700, color: s.color, lineHeight: 1.3 }}>
            {s.label}
          </Typography>
          {detail && (
            <Typography variant="caption" sx={{ fontSize: 12, color: 'text.secondary', lineHeight: 1.4 }}>
              {detail}
            </Typography>
          )}
        </Box>
      </Box>

      {/* Checks */}
      {report.checks.length > 0 && (
        <Box sx={{ px: 1.25, py: 0.9, display: 'flex', flexDirection: 'column', gap: 0.8 }}>
          {report.checks.map((c, i) => <CheckRow key={i} check={c} />)}
        </Box>
      )}
    </Box>
  );
}
