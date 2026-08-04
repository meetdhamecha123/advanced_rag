import RichMarkdown from './RichMarkdown';

interface Props {
  content: string;
  dense?: boolean;
}

/**
 * MarkdownRenderer — assistant answers on the Agent surface.
 *
 * Thin wrapper over the shared RichMarkdown renderer. No `renderCitation` is passed, so
 * inline [Source 3] / [7] markers are STRIPPED: the backend already strips them from the
 * saved message (leaving them in the streamed text made the answer visibly change on
 * refresh), and sources are surfaced separately as citation cards.
 */
export default function MarkdownRenderer({ content, dense = false }: Props) {
  return <RichMarkdown content={content} dense={dense} />;
}
