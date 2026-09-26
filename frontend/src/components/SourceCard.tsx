import type { DocumentCitation, LiveSource } from "../store/session";

/**
 * Perplexica-style source affordances for the transcript and source panels.
 *
 * The CSP is `img-src 'self' data:`, so remote favicons can never load; a
 * deterministic letter avatar (hostname initial on a hostname-hashed hue)
 * stands in — no network, stable across renders.
 */

export function hostnameOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/**
 * Source URLs reach here from search results and fetched pages, so they are
 * untrusted. Every current producer scheme-checks before storing, but React
 * does not sanitize `href`, and this is the same control MarkdownMessage
 * applies to model output — keeping it here means a future producer cannot
 * quietly turn a stored `javascript:` URL into a navigable link.
 */
function safeHref(url: string): string | undefined {
  return /^https?:\/\//i.test(url) ? url : undefined;
}

/** Deterministic hue from a hostname, spread across the wheel. */
export function hostHue(host: string): number {
  let hash = 0;
  for (let i = 0; i < host.length; i += 1) {
    hash = (hash * 31 + host.charCodeAt(i)) | 0;
  }
  return ((hash % 360) + 360) % 360;
}

export function SourceFavicon({ url }: { url: string }) {
  const host = hostnameOf(url);
  const letter = (host[0] ?? "?").toUpperCase();
  const hue = hostHue(host);
  return (
    <span
      className="source-favicon"
      aria-hidden
      style={{
        background: `hsl(${hue} 55% 45% / 0.18)`,
        color: `hsl(${hue} 60% 42%)`,
      }}
    >
      {letter}
    </span>
  );
}

/** Compact chip: ordinal badge + letter avatar + hostname; links out. */
export function SourceChip({ source }: { source: LiveSource }) {
  const host = hostnameOf(source.url);
  const href = safeHref(source.url);
  const body = (
    <>
      <span className="source-chip-ordinal">[{source.ordinal}]</span>
      <SourceFavicon url={source.url} />
      <span className="source-chip-host">{host}</span>
    </>
  );
  if (!href) {
    // Still show the source — it is real evidence — but never navigate to it.
    return (
      <span className="source-chip source-chip-inert" title={source.title ?? source.url}>
        {body}
      </span>
    );
  }
  return (
    <a
      className="source-chip"
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      title={source.title ?? source.url}
    >
      {body}
    </a>
  );
}

/**
 * Chip for a document out of the user's own library.
 *
 * Shares the chip idiom with a web source but not its machinery: there is no
 * hostname to initial, no host hue to derive, and nothing to navigate to. The
 * avatar takes the title's initial instead, and the whole chip is inert —
 * inventing an href for a local document is precisely the thing that would
 * make a citation lie about where the answer came from.
 */
export function DocumentChip({ citation }: { citation: DocumentCitation }) {
  const letter = (citation.title.trim()[0] ?? "?").toUpperCase();
  const hue = hostHue(citation.title);
  return (
    <span className="source-chip source-chip-document" title={citation.title}>
      <span className="source-chip-ordinal">[{citation.ordinal}]</span>
      <span
        className="source-favicon"
        aria-hidden
        style={{
          background: `hsl(${hue} 55% 45% / 0.18)`,
          color: `hsl(${hue} 60% 42%)`,
        }}
      >
        {letter}
      </span>
      <span className="source-chip-host">{citation.title}</span>
    </span>
  );
}

/** Row of chips under a completed search/fetch/retrieval tool card. */
export function SourceChipRow({
  sources,
  documents = [],
}: {
  sources: LiveSource[];
  /** Library documents the same call drew passages from. */
  documents?: DocumentCitation[];
}) {
  if (sources.length === 0 && documents.length === 0) return null;
  return (
    <div className="source-chip-row" aria-label="Sources found">
      {sources.map((source) => (
        <SourceChip key={`${source.ordinal}:${source.url}`} source={source} />
      ))}
      {documents.map((citation) => (
        <DocumentChip key={`doc:${citation.documentId}`} citation={citation} />
      ))}
    </div>
  );
}

/** Fuller card used in source lists: title, hostname, ordinal. */
export function SourceCard({
  source,
  onOpen,
}: {
  source: LiveSource;
  onOpen?: (source: LiveSource) => void;
}) {
  const host = hostnameOf(source.url);
  return (
    <button
      type="button"
      className="source-card"
      data-ordinal={source.ordinal}
      onClick={() => onOpen?.(source)}
    >
      <SourceFavicon url={source.url} />
      <span className="source-card-text">
        <span className="source-card-title">{source.title || host}</span>
        <span className="source-card-host">{host}</span>
      </span>
      <span className="source-chip-ordinal">[{source.ordinal}]</span>
    </button>
  );
}
