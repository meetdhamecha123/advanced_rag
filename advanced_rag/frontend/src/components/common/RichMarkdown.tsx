/**
 * RichMarkdown — the single markdown renderer for assistant answers.
 *
 * Replaces the hand-rolled line-by-line parser that used to live in WorkspaceChat.
 * That one split the message text at every citation marker and fed each fragment to a
 * BLOCK renderer, which is what put every [n] chip on its own row, left orphan "."
 * paragraphs behind, and tore markdown tables in half (a row whose closing "|" ended up
 * in the next fragment stopped looking like a table row and rendered as raw pipes).
 *
 * Here the text is NEVER split. It goes through remark/rehype intact, and citation
 * markers are resolved at the LEAF level — inside the already-parsed <p>/<li>/<td>/…
 * children — so a citation can never break a block, a sentence, or a table cell.
 *
 * Citations:
 *   • `renderCitation` given  → each [n] becomes that inline node (Workspace: a chip
 *                               with a source popover).
 *   • omitted                 → markers are stripped and the punctuation repaired
 *                               (Agent: sources are shown as separate citation cards).
 */

import { Children, type ComponentPropsWithoutRef, type ElementType, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Box, alpha } from '@mui/material';
import { useTheme } from '@mui/material/styles';

/** [Source 3] · [Source 3, p.2] · [7] · [2,3] — the shapes the synthesiser emits. */
const CITATION_SRC = String.raw`\[(?:Source\s*)?(\d+(?:\s*,\s*\d+)*)(?:\s*,\s*p\.\s*\d+)?\]`;
const newCitationRe = () => new RegExp(CITATION_SRC, 'gi');

export type RenderCitation = (index: number, key: string) => ReactNode;

/** Props react-markdown hands a component override. */
type MdProps<E extends ElementType> = ComponentPropsWithoutRef<E> & {
  node?: unknown;
  children?: ReactNode;
};

/** Everything except react-markdown's internal `node` and the children we render
 *  ourselves — `node` is not a DOM attribute and React warns if it reaches one. */
function domProps(props: object): Record<string, unknown> {
  const rest: Record<string, unknown> = { ...(props as Record<string, unknown>) };
  delete rest.node;
  delete rest.children;
  return rest;
}

/** Remove citation markers and repair the punctuation/whitespace they leave behind. */
function stripCitations(s: string): string {
  return s
    .replace(newCitationRe(), '')
    .replace(/[ \t]+([,;:.!?])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ');
}

/**
 * Resolve citation markers inside ONE already-parsed child.
 * Only string children are touched — element children are returned untouched and get
 * their own pass when their component override runs.
 */
function resolveChild(child: ReactNode, keyPrefix: string, render?: RenderCitation): ReactNode {
  if (typeof child !== 'string') return child;
  const re = newCitationRe();
  if (!re.test(child)) return child;

  if (!render) return stripCitations(child);

  re.lastIndex = 0;
  const out: ReactNode[] = [];
  let last = 0;
  let k = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(child)) !== null) {
    if (m.index > last) out.push(child.slice(last, m.index));
    // "[2,3]" is two citations, not one.
    for (const part of m[1].split(',')) {
      const idx = parseInt(part.trim(), 10);
      if (!Number.isNaN(idx)) out.push(render(idx, `${keyPrefix}-c${k++}`));
    }
    last = re.lastIndex;
  }
  if (last < child.length) out.push(child.slice(last));
  return out;
}

interface Props {
  content: string;
  /** Compact scale for narrow columns (the Workspace right panel). */
  dense?: boolean;
  /** Render [n] inline. Omit to strip the markers instead. */
  renderCitation?: RenderCitation;
}

export default function RichMarkdown({ content, dense = false, renderCitation }: Props) {
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  /** Resolve citations across an element's children. */
  const cite = (children: ReactNode, keyPrefix: string): ReactNode =>
    Children.map(children, (child, i) => resolveChild(child, `${keyPrefix}-${i}`, renderCitation));

  // One typographic scale, driven by `dense`. Everything below derives from it so the
  // rhythm stays consistent between the wide Agent column and the narrow Workspace panel.
  const fs = dense ? 0.8 : 0.9;                 // body, rem
  const codeBg = isDark ? '#0d1117' : '#f6f8fa';
  const accent = isDark ? '#7FB4E6' : theme.palette.primary.main;
  const rule = theme.palette.divider;

  const heading = (level: 1 | 2 | 3 | 4) => {
    const size = { 1: fs + 0.28, 2: fs + 0.16, 3: fs + 0.07, 4: fs }[level];
    return (props: MdProps<'h1'>) => (
      <Box
        component={`h${level}` as 'h1'}
        {...domProps(props)}
        sx={{
          fontSize: `${size}rem`,
          fontWeight: level <= 2 ? 700 : 650,
          lineHeight: 1.35,
          letterSpacing: '-0.01em',
          color: theme.palette.text.primary,
          mt: level === 1 ? 2.5 : level === 2 ? 2.25 : 1.75,
          mb: level <= 2 ? 1 : 0.65,
          '&:first-of-type': { mt: 0 },
          // A subtle rule under the top two levels gives the answer real document
          // structure instead of a wall of same-weight bold text.
          ...(level <= 2 && { pb: 0.5, borderBottom: `1px solid ${alpha(rule, 0.7)}` }),
        }}
      >
        {cite(props.children, `h${level}`)}
      </Box>
    );
  };

  return (
    <Box
      sx={{
        fontSize: `${fs}rem`,
        lineHeight: 1.75,
        color: theme.palette.text.primary,
        wordBreak: 'break-word',
        '& > :first-of-type': { mt: 0 },
        '& > :last-child': { mb: 0 },
      }}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: heading(1),
          h2: heading(2),
          h3: heading(3),
          h4: heading(4),

          p: (props: MdProps<'p'>) => (
            <Box component="p" {...domProps(props)} sx={{ my: 1.1, lineHeight: 1.75 }}>
              {cite(props.children, 'p')}
            </Box>
          ),

          ul: (props: MdProps<'ul'>) => (
            <Box
              component="ul"
              {...domProps(props)}
              sx={{
                my: 1.1, pl: 2.5, listStyle: 'disc',
                '& ul': { my: 0.4, listStyle: 'circle' },
                '& ul ul': { listStyle: 'square' },
              }}
            >
              {props.children}
            </Box>
          ),
          ol: (props: MdProps<'ol'>) => (
            <Box
              component="ol"
              {...domProps(props)}
              sx={{ my: 1.1, pl: 2.5, listStyle: 'decimal', '& ol': { my: 0.4, listStyle: 'lower-alpha' } }}
            >
              {props.children}
            </Box>
          ),
          li: (props: MdProps<'li'>) => (
            <Box
              component="li"
              {...domProps(props)}
              sx={{
                my: 0.35, lineHeight: 1.7,
                '&::marker': { color: alpha(theme.palette.text.secondary, 0.75) },
                // A loose list wraps each item's text in <p>; a block <p> here would push
                // the text onto the line below its own bullet.
                '& > p': { my: 0, display: 'inline' },
                '& > p + p': { display: 'block', mt: 0.5 },
                '& > ul, & > ol': { display: 'block' },
              }}
            >
              {cite(props.children, 'li')}
            </Box>
          ),

          // Wide tables scroll inside their own container — never the whole chat column.
          table: (props: MdProps<'table'>) => (
            <Box sx={{ my: 1.5, overflowX: 'auto', border: `1px solid ${rule}`, borderRadius: 2 }}>
              <Box
                component="table"
                {...domProps(props)}
                sx={{ width: '100%', borderCollapse: 'collapse', fontSize: `${fs - 0.02}rem` }}
              >
                {props.children}
              </Box>
            </Box>
          ),
          th: (props: MdProps<'th'>) => (
            <Box
              component="th"
              {...domProps(props)}
              sx={{
                px: 1.4, py: 0.9, textAlign: 'left', fontWeight: 700, whiteSpace: 'nowrap',
                bgcolor: isDark ? alpha('#fff', 0.06) : alpha(theme.palette.primary.main, 0.05),
                borderBottom: `1px solid ${rule}`,
              }}
            >
              {cite(props.children, 'th')}
            </Box>
          ),
          td: (props: MdProps<'td'>) => (
            <Box
              component="td"
              {...domProps(props)}
              sx={{ px: 1.4, py: 0.8, verticalAlign: 'top', borderBottom: `1px solid ${alpha(rule, 0.6)}` }}
            >
              {cite(props.children, 'td')}
            </Box>
          ),
          tr: (props: MdProps<'tr'>) => (
            <Box
              component="tr"
              {...domProps(props)}
              sx={{
                '&:last-of-type td': { borderBottom: 'none' },
                '&:hover': { bgcolor: isDark ? alpha('#fff', 0.03) : alpha('#000', 0.02) },
              }}
            >
              {props.children}
            </Box>
          ),

          // Fenced blocks used to be dropped entirely by the old parser.
          code: (props: MdProps<'code'>) => {
            const isBlock = typeof props.className === 'string' && props.className.startsWith('language-');
            return (
              <Box
                component="code"
                {...domProps(props)}
                sx={
                  isBlock
                    ? { fontFamily: '"Fira Code", Consolas, monospace', fontSize: '0.86em', lineHeight: 1.65 }
                    : {
                        fontFamily: '"Fira Code", Consolas, monospace',
                        fontSize: '0.86em', fontWeight: 500,
                        px: 0.7, py: 0.15, borderRadius: 1,
                        bgcolor: isDark ? alpha('#7FB4E6', 0.16) : alpha(theme.palette.primary.main, 0.09),
                        color: isDark ? '#9ECBF5' : theme.palette.primary.dark,
                      }
                }
              >
                {props.children}
              </Box>
            );
          },
          pre: (props: MdProps<'pre'>) => (
            <Box
              component="pre"
              {...domProps(props)}
              sx={{
                my: 1.5, p: 1.75, borderRadius: 2, overflowX: 'auto',
                bgcolor: codeBg, border: `1px solid ${rule}`,
                '& code': { bgcolor: 'transparent', color: theme.palette.text.primary, px: 0, py: 0 },
              }}
            >
              {props.children}
            </Box>
          ),

          blockquote: (props: MdProps<'blockquote'>) => (
            <Box
              component="blockquote"
              {...domProps(props)}
              sx={{
                my: 1.5, ml: 0, pl: 1.75, py: 0.75, pr: 1.25,
                borderLeft: `3px solid ${accent}`,
                borderRadius: '0 8px 8px 0',
                bgcolor: alpha(accent, isDark ? 0.08 : 0.05),
                '& p': { my: 0.4 },
              }}
            >
              {props.children}
            </Box>
          ),

          hr: (props: MdProps<'hr'>) => (
            <Box component="hr" {...domProps(props)} sx={{ border: 'none', borderTop: `1px solid ${rule}`, my: 2.25 }} />
          ),

          a: (props: MdProps<'a'>) => (
            <Box
              component="a"
              target="_blank"
              rel="noopener noreferrer"
              {...domProps(props)}
              sx={{
                color: accent, textDecoration: 'none', fontWeight: 500,
                borderBottom: `1px solid ${alpha(accent, 0.35)}`,
                '&:hover': { borderBottomColor: accent },
              }}
            >
              {cite(props.children, 'a')}
            </Box>
          ),

          strong: (props: MdProps<'strong'>) => (
            <Box component="strong" {...domProps(props)} sx={{ fontWeight: 700, color: theme.palette.text.primary }}>
              {cite(props.children, 'strong')}
            </Box>
          ),
          em: (props: MdProps<'em'>) => (
            <Box component="em" {...domProps(props)} sx={{ fontStyle: 'italic' }}>
              {cite(props.children, 'em')}
            </Box>
          ),
          del: (props: MdProps<'del'>) => (
            <Box component="del" {...domProps(props)} sx={{ opacity: 0.65 }}>
              {cite(props.children, 'del')}
            </Box>
          ),
        }}
      >
        {content || ''}
      </ReactMarkdown>
    </Box>
  );
}
