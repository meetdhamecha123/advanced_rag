import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Box, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';

interface Props {
  content: string;
}

export default function MarkdownRenderer({ content }: Props) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  return (
    <Box
      sx={{
        '& p': { my: 1, lineHeight: 1.7, color: theme.palette.text.primary },
        '& h1, & h2, & h3': { mt: 2, mb: 1, fontWeight: 700, color: theme.palette.text.primary },
        '& ul, & ol': { pl: 3, my: 1 },
        '& li': { mb: 0.5, lineHeight: 1.6, color: theme.palette.text.primary },
        '& code': {
          bgcolor: alpha(theme.palette.primary.main, isDark ? 0.15 : 0.08),
          color: theme.palette.primary.main,
          px: 0.8,
          py: 0.2,
          borderRadius: 1,
          fontSize: '0.85em',
          fontFamily: '"Fira Code", "Consolas", monospace',
        },
        '& pre': {
          bgcolor: isDark ? alpha('#000', 0.3) : alpha(theme.palette.primary.main, 0.03),
          border: `1px solid ${theme.palette.divider}`,
          borderRadius: 2,
          p: 2,
          overflow: 'auto',
          my: 1.5,
          '& code': {
            bgcolor: 'transparent',
            px: 0,
            py: 0,
            fontSize: '0.85em',
          },
        },
        '& blockquote': {
          borderLeft: `3px solid ${theme.palette.primary.main}`,
          pl: 2,
          ml: 0,
          color: theme.palette.text.secondary,
          fontStyle: 'italic',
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
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
    </Box>
  );
}
