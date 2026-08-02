import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Box, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';

interface Props {
  content: string;
}

/** Inline citation markers the synthesiser emits: [Source 3], [Source 3, p.2], [7], [2,3].
 *  The backend strips these from the SAVED message, so leaving them in the streamed
 *  text meant the answer visibly changed on refresh — and while streaming each marker
 *  landed on its own row, splitting one bullet into three. Sources are surfaced as
 *  citation cards, so the inline markers are redundant clutter either way. */
const CITATION_MARKER = /\s*\[(?:Source\s+\d+(?:,\s*p\.\s*\d+)?|\d+(?:\s*,\s*\d+)*)\]/gi;

function stripInlineCitations(md: string): string {
  return (md || '')
    .replace(CITATION_MARKER, '')
    // Repair punctuation and dangling separators left behind by the removal.
    .replace(/[ \t]+([,;:.!?])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/^[ \t]*[—–-]\s*$/gm, '');
}

export default function MarkdownRenderer({ content }: Props) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';
  const cleaned = stripInlineCitations(content);

  return (
    <Box
      sx={{
        '& p': { my: 1, lineHeight: 1.7, color: theme.palette.text.primary },
        '& h1, & h2, & h3': { mt: 2, mb: 1, fontWeight: 700, color: theme.palette.text.primary },
        '& ul, & ol': { pl: 3, my: 1.25 },
        '& li': {
          mb: 0.75, lineHeight: 1.7, color: theme.palette.text.primary,
          // A list item's own paragraphs must stay inline. ReactMarkdown wraps loose
          // list content in <p>, and a block <p> pushed the citation marker and the
          // "— description" onto separate rows, turning one bullet into three.
          '& > p': { display: 'inline', my: 0 },
          '& > p + p': { display: 'block', mt: 0.25 },
        },
        // Citation markers ([7], [Source 3]) sit INSIDE the sentence. Superscript keeps
        // them out of the reading line instead of interrupting it.
        '& sup, & .citation-ref': {
          fontSize: '0.68em', verticalAlign: 'super', lineHeight: 0,
          color: theme.palette.text.secondary, ml: 0.25,
        },
        '& hr': {
          border: 'none',
          borderTop: `1px solid ${theme.palette.divider}`,
          my: 2.5,
        },
        '& code': {
          // The primary blue (#1A548A) is too dark to read on the dark page bg, so
          // inline code used a near-invisible dark-blue. Use a LIGHT blue on dark
          // and the darker primary on light — both high-contrast against their bg.
          bgcolor: isDark ? alpha('#7FB4E6', 0.16) : alpha(theme.palette.primary.main, 0.09),
          color: isDark ? '#9ECBF5' : theme.palette.primary.dark,
          px: 0.8,
          py: 0.2,
          borderRadius: 1,
          fontSize: '0.85em',
          fontWeight: 500,
          fontFamily: '"Fira Code", "Consolas", monospace',
        },
        '& pre': {
          bgcolor: isDark ? '#0d1117' : '#f6f8fa',
          border: `1px solid ${theme.palette.divider}`,
          borderRadius: 2,
          p: 2,
          overflow: 'auto',
          my: 1.5,
          '& code': {
            // Reset the inline-code accent colour — block content must be
            // high-contrast body text, not the dark-blue primary on near-black.
            bgcolor: 'transparent',
            color: theme.palette.text.primary,
            px: 0,
            py: 0,
            fontSize: '0.85em',
            lineHeight: 1.6,
          },
        },
        '& blockquote': {
          borderLeft: `3px solid ${isDark ? '#7FB4E6' : theme.palette.primary.main}`,
          pl: 2,
          py: 0.5,
          my: 1.5,
          ml: 0,
          borderRadius: '0 6px 6px 0',
          bgcolor: alpha(isDark ? '#7FB4E6' : theme.palette.primary.main, isDark ? 0.08 : 0.05),
          color: theme.palette.text.primary,   // was text.secondary — too dim to read
          fontStyle: 'normal',
        },
        '& table': { borderCollapse: 'collapse', width: '100%', my: 1.5 },
        '& th, & td': {
          border: `1px solid ${theme.palette.divider}`,
          px: 1.5,
          py: 1,
          textAlign: 'left',
          fontSize: '0.875rem',
        },
        '& th': {
          bgcolor: isDark ? alpha('#fff', 0.05) : alpha(theme.palette.primary.main, 0.04),
          fontWeight: 600,
        },
        '& a': {
          color: theme.palette.primary.light,
          textDecoration: 'none',
          '&:hover': { textDecoration: 'underline' },
        },
        '& strong': { color: theme.palette.text.primary, fontWeight: 600 },
      }}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{cleaned}</ReactMarkdown>
    </Box>
  );
}
