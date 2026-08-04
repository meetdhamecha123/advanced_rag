/**
 * Format bytes to human-readable file size.
 */
export function formatFileSize(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
}

/**
 * A real timezone designator: trailing `Z`, or a signed offset (`+05:30`, `-0800`).
 *
 * This must be anchored on the SIGN. The previous check tested `/\d{2}:\d{2}$/` against
 * the last 5 characters to spot an offset — but a naive timestamp ending in seconds
 * ("2026-08-04T14:32:55" → "32:55") matches that too. Such timestamps were therefore
 * left un-normalized and parsed as LOCAL time, so a just-created item rendered as
 * "5h ago" in UTC+5:30. It only bit when the backend emitted no fractional seconds,
 * which is why the wrong times looked intermittent.
 */
const HAS_TIMEZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/**
 * Parse a backend timestamp as UTC.
 * The API sends naive UTC (no designator), so anything without one gets a 'Z'.
 */
export function parseUtc(iso: string | number | Date): Date {
  if (iso instanceof Date) return iso;
  if (typeof iso === 'number') return new Date(iso);
  return new Date(HAS_TIMEZONE.test(iso) ? iso : `${iso}Z`);
}

/**
 * Format ISO date string to relative or absolute display.
 */
export function formatDate(iso: string): string {
  const d = parseUtc(iso);
  const now = new Date();
  const diffMs = now.getTime() - d.getTime();
  const diffMin = Math.floor(diffMs / 60_000);

  // Clock skew can put a fresh server timestamp slightly in the future; that is
  // "Just now", never a negative age.
  if (diffMin < 1) return 'Just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

/**
 * Format milliseconds to human-readable duration.
 */
export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return '—';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}
