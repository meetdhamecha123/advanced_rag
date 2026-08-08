/**
 * SynapseLogo — the product mark.
 *
 * A synapse is one signal branching across a gap into several receptors, which is
 * exactly what the product does: a single plain-English question fans out to
 * documents, databases and workspace tools, then converges into one answer.
 *
 * Drawn on a 24x24 grid with `currentColor` so it inherits the surrounding text
 * colour and works on either theme without a second asset. No fills beyond the
 * nodes — the mark has to stay legible at 16px in a browser tab.
 */
interface Props {
  /** Rendered size in px. 16–20 for chrome, 28+ for headers. */
  size?: number;
  /** Accessible label. Pass null for decorative use next to a visible wordmark. */
  title?: string | null;
}

export default function SynapseLogo({ size = 20, title = 'Synapse' }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      role={title ? 'img' : 'presentation'}
      aria-label={title ?? undefined}
      aria-hidden={title ? undefined : true}
      style={{ display: 'block', flexShrink: 0 }}
    > 
      {/* Sending terminal */}
      <circle cx="5" cy="12" r="2.75" fill="currentColor" />

      {/* Signal paths crossing the synaptic gap. Held at partial opacity so the
          nodes read as the structure and the paths as the connection. */}
      <g stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" opacity="0.55">
        <path d="M8.2 12C11 12 11.8 6.6 15.2 6.6" />
        <path d="M8.2 12H15.2" />
        <path d="M8.2 12C11 12 11.8 17.4 15.2 17.4" />
      </g>

      {/* Receptors */}
      <circle cx="18" cy="6.6" r="1.9" fill="currentColor" />
      <circle cx="18" cy="12" r="1.9" fill="currentColor" />
      <circle cx="18" cy="17.4" r="1.9" fill="currentColor" />
    </svg>
  );
}
