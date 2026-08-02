/**
 * ScrapeResultCard — terminal view of a website→table scrape.
 *
 * Shows what was extracted (source, pages, shape), a preview of the rows, and the
 * CSV/Excel downloads. When the scrape registered itself as a DB connection we say
 * so, because that's the payoff: the data is immediately queryable/chartable.
 */
import {
  Box, Paper, Typography, Chip, Button, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, Tooltip,
} from '@mui/material';
import { useTheme, alpha } from '@mui/material/styles';
import {
  DownloadRounded, TableChartRounded, LanguageRounded, StorageRounded,
  ErrorOutlineRounded,
} from '@mui/icons-material';
import type { ScrapeResultEvent } from '@/api/agent';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';
const API_KEY = import.meta.env.VITE_API_KEY || '';

/** Build a download URL for a produced file (key travels as a query param because
 *  this is a plain anchor navigation, not a fetch we can add headers to). */
function downloadUrl(path: string): string {
  const q = new URLSearchParams({ path });
  if (API_KEY) q.set('api_key', API_KEY);
  return `${API_BASE}/agent/scrape/download?${q.toString()}`;
}

export default function ScrapeResultCard({ data }: { data: ScrapeResultEvent }) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  if (!data.ok) {
    return (
      <Paper variant="outlined" sx={{ p: 1.5, mt: 1, borderRadius: 2, display: 'flex', gap: 1, alignItems: 'flex-start' }}>
        <ErrorOutlineRounded color="warning" sx={{ fontSize: 20, mt: 0.2 }} />
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="body2" sx={{ fontWeight: 600 }}>Scrape didn’t return data</Typography>
          <Typography variant="caption" color="text.secondary">
            {data.error || 'No matching rows found.'} — {data.url}
          </Typography>
        </Box>
      </Paper>
    );
  }

  const cols = data.columns || [];
  const preview = data.preview || [];

  return (
    <Paper variant="outlined" sx={{ mt: 1, borderRadius: 2, overflow: 'hidden' }}>
      {/* Header — what we got, from where */}
      <Box sx={{
        px: 1.5, py: 1, display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap',
        bgcolor: alpha(theme.palette.primary.main, isDark ? 0.1 : 0.05),
        borderBottom: `1px solid ${theme.palette.divider}`,
      }}>
        <TableChartRounded sx={{ fontSize: 18, color: 'primary.main' }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          {data.rows} rows × {cols.length} columns
        </Typography>
        <Tooltip title={data.url}>
          <Chip
            size="small" variant="outlined" icon={<LanguageRounded sx={{ fontSize: 14 }} />}
            label={`${data.host} · ${data.pages} page${data.pages === 1 ? '' : 's'}`}
            sx={{ height: 22, fontSize: 11 }}
          />
        </Tooltip>
        {data.connection_id && (
          <Tooltip title="Added to Connections — you can query and chart this like any database">
            <Chip
              size="small" color="success" variant="outlined"
              icon={<StorageRounded sx={{ fontSize: 14 }} />} label="Queryable"
              sx={{ height: 22, fontSize: 11 }}
            />
          </Tooltip>
        )}
        <Box sx={{ flex: 1 }} />
        {data.csv_path && (
          <Button size="small" startIcon={<DownloadRounded sx={{ fontSize: 16 }} />}
            href={downloadUrl(data.csv_path)} sx={{ textTransform: 'none', fontSize: 12 }}>
            CSV
          </Button>
        )}
        {data.xlsx_path && (
          <Button size="small" startIcon={<DownloadRounded sx={{ fontSize: 16 }} />}
            href={downloadUrl(data.xlsx_path)} sx={{ textTransform: 'none', fontSize: 12 }}>
            Excel
          </Button>
        )}
      </Box>

      {/* Preview — first rows only; the full set is in the download */}
      {preview.length > 0 && (
        <TableContainer sx={{ maxHeight: 300, overflowX: 'auto' }}>
          <Table size="small" stickyHeader>
            <TableHead>
              <TableRow>
                {cols.map((c) => (
                  <TableCell key={c} sx={{ fontWeight: 700, fontSize: 11.5, whiteSpace: 'nowrap' }}>
                    {c}
                  </TableCell>
                ))}
              </TableRow>
            </TableHead>
            <TableBody>
              {preview.map((row, i) => (
                <TableRow key={i} hover>
                  {cols.map((c) => (
                    <TableCell key={c} sx={{ fontSize: 11.5, maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {row[c] == null ? '—' : String(row[c])}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      <Box sx={{ px: 1.5, py: 0.75, borderTop: `1px solid ${theme.palette.divider}` }}>
        <Typography variant="caption" color="text.secondary">
          {preview.length < (data.rows || 0)
            ? `Showing first ${preview.length} of ${data.rows} rows — download for the full set.`
            : 'Full result shown.'}
          {data.used_fallback ? ' · extracted per page (fallback)' : ''}
        </Typography>
      </Box>
    </Paper>
  );
}
