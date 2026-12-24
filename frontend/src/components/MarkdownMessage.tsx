import {
  lazy,
  memo,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { openInCanvas } from "../lib/canvas";
import { normalizeMath, useMathPlugins } from "../lib/markdownMath";
import { highlightCode, type HighlightedLine } from "../lib/syntaxHighlight";
import { streamingMarkdown } from "../lib/streamingMarkdown";

const MermaidDiagram = lazy(() => import("./MermaidDiagram"));

/** Standards-compliant, sanitized Markdown for model and report output. */
export function MarkdownMessage({
  text,
  onCitation,
  citationTitle,
  streaming = false,
}: {
  text: string;
  onCitation?: (number: number) => void;
  /** Hover text for a citation: the excerpt that supports it. */
  citationTitle?: (number: number) => string | undefined;
  streaming?: boolean;
}) {
  const blocks = useMemo(() => (streaming ? streamingMarkdown(text) : null), [text, streaming]);
  return (
    <div className="markdown-message">
      {blocks ? (
        <>
          {blocks.settled.map((block, index) => (
            <MarkdownBody
              key={index}
              text={block}
              onCitation={onCitation}
              citationTitle={citationTitle}
            />
          ))}
          {blocks.tail && (
            <MarkdownBody
              key={blocks.settled.length}
              text={blocks.tail}
              onCitation={onCitation}
              citationTitle={citationTitle}
              streaming
            />
          )}
        </>
      ) : (
        <MarkdownBody text={text} onCitation={onCitation} citationTitle={citationTitle} />
      )}
    </div>
  );
}

const MarkdownBody = memo(function MarkdownBody({
  text,
  onCitation,
  citationTitle,
  streaming = false,
}: {
  text: string;
  onCitation?: (number: number) => void;
  citationTitle?: (number: number) => string | undefined;
  streaming?: boolean;
}) {
  const markdown = useMemo(
    () => normalizeMath(onCitation ? linkifyCitations(text) : text),
    [onCitation, text],
  );
  const math = useMathPlugins(markdown);
  const components = useMemo<Components>(
    () => ({
      // Every fenced block is a code block, tagged or not (B-011): the
      // untagged ones used to fall through to inline `code` and render as a
      // one-line chip with their line breaks collapsed.
      pre: ({ node, children }) => {
        const code = node?.children.find(
          (child) => child.type === "element" && child.tagName === "code",
        );
        if (!code || code.type !== "element") return <pre>{children}</pre>;
        const classes = code.properties.className;
        const language =
          (Array.isArray(classes) ? classes : [])
            .map(String)
            .find((name) => name.startsWith("language-"))
            ?.slice("language-".length) ?? "";
        return (
          <CodeBlock
            value={hastText(code).replace(/\n$/, "")}
            language={language}
            streaming={streaming}
          />
        );
      },
      // A wide table has to scroll inside its own box: the transcript scroller
      // cannot scroll sideways, and its rows are absolutely positioned, so an
      // over-wide table would simply be clipped.
      table: ({ children }) => (
        <div className="markdown-table-scroll">
          <table dir="auto">{children}</table>
        </div>
      ),
      // Never fetched: an address a model writes can carry what it has read to
      // whoever it names. The app's policy blocks the request too (main.py),
      // which left a broken picture; this says what is there and links to it.
      img: ({ src, alt }) => {
        const label = `Image: ${alt || "no description"}`;
        return typeof src === "string" && /^https?:\/\//i.test(src) ? (
          <a href={src} target="_blank" rel="noopener noreferrer">
            {label}
          </a>
        ) : (
          <span className="unsafe-markdown-link">{label}</span>
        );
      },
      // Only inline code reaches here; blocks are taken whole by `pre`. Code is
      // left to right in every language, and does not decide the way the text
      // around it runs.
      code: ({ children }) => <code dir="ltr">{children}</code>,
      // An Arabic or Hebrew list has its bullets, a quote its bar and a table
      // its first column on the right. Paragraphs and headings need no more
      // than CSS (`unicode-bidi` in chat.css).
      ul: ({ className, children }) => (
        <ul dir="auto" className={className}>
          {children}
        </ul>
      ),
      ol: ({ className, start, children }) => (
        <ol dir="auto" className={className} start={start}>
          {children}
        </ol>
      ),
      blockquote: ({ children }) => <blockquote dir="auto">{children}</blockquote>,
      a: ({ href, children }) => {
        const citation = /^#citation-(\d+)$/.exec(href ?? "");
        if (citation && onCitation) {
          const number = Number(citation[1]);
          return (
            <button
              className="citation-link"
              onClick={() => onCitation(number)}
              aria-label={`Open citation ${number}`}
              title={citationTitle?.(number)}
            >
              {children}
            </button>
          );
        }
        if (/^https?:\/\//i.test(href ?? "")) {
          return (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          );
        }
        // Model output is untrusted. Relative URLs, file: links, javascript:,
        // custom protocols, and data: URLs must not navigate the desktop shell.
        return (
          <span
            className="unsafe-markdown-link"
            title="This link was not made clickable: its address does not use http or https."
          >
            {children}
          </span>
        );
      },
    }),
    [onCitation, citationTitle, streaming],
  );

  return (
    <ReactMarkdown
      remarkPlugins={math ? [remarkGfm, ...math.remark] : [remarkGfm]}
      rehypePlugins={math ? [rehypeSanitize, ...math.rehype] : [rehypeSanitize]}
      components={components}
    >
      {markdown}
    </ReactMarkdown>
  );
});

function CodeBlock({
  value,
  language,
  streaming,
}: {
  value: string;
  language: string;
  streaming: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [wrap, setWrap] = useState(false);
  const [showSource, setShowSource] = useState(false);
  const diagram = language === "mermaid" && !streaming;
  // The highlighted text is kept beside the tokens. Highlighting is async, so
  // by the time it lands `value` may already have grown; rendering those tokens
  // would silently drop the characters that arrived in between.
  const [highlight, setHighlight] = useState<{
    text: string;
    lines: HighlightedLine[];
  } | null>(null);

  const highlightedAt = useRef(0);
  useEffect(() => {
    let active = true;
    // Deliberately *not* cleared first — see the prefix logic below.
    // Always the dark palette: `.code-block` paints a fixed dark ground in both
    // themes, and light-theme tokens drawn on it (dark blue, dark grey) left
    // parameters and strings almost invisible in the light theme.
    const highlightNow = () => {
      highlightedAt.current = Date.now();
      void highlightCode(value, language, true)
        .then((lines) => {
          // `null` means the language has no grammar — render it as plain text.
          if (active) setHighlight(lines ? { text: value, lines } : null);
        })
        .catch(() => {
          if (active) setHighlight(null);
        });
    };
    // The whole block is highlighted again each time, on the main thread. A slow
    // model leaves a pause after every word, and without a rest that grows with
    // the block, a long file froze the window over and over as it was written.
    const rest = value.length / 10 - (Date.now() - highlightedAt.current);
    const timer = streaming ? window.setTimeout(highlightNow, Math.max(120, rest)) : null;
    if (!streaming) highlightNow();
    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [language, value, streaming]);

  // Highlighting is async and a streaming block grows under it, so the settled
  // tokens always describe an older, shorter `value`. Streaming only ever
  // appends, though — so when the current text extends what was highlighted we
  // can render the settled prefix highlighted and the newly-arrived tail as
  // plain text. Dropping the tokens instead (what this did before) reset the
  // block to unhighlighted text on *every* delta, so a fenced block flickered
  // for the entire length of the answer.
  const settled = highlight && value.startsWith(highlight.text) ? highlight : null;
  const tokens = settled?.lines ?? null;
  const pending = settled ? value.slice(settled.text.length) : value;

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1_200);
    } catch {
      // Clipboard access can be denied by the desktop permission boundary.
    }
  }

  const source: ReactNode = (
    <pre>
      <code>
        {tokens?.map((line, lineIndex) => (
          <span className="shiki-line" key={lineIndex}>
            {line.map((token, tokenIndex) => (
              <span key={tokenIndex} style={tokenStyle(token)}>
                {token.content}
              </span>
            ))}
            {lineIndex < tokens.length - 1 ? "\n" : null}
          </span>
        ))}
        {pending}
      </code>
    </pre>
  );

  return (
    <div className={`code-block${wrap ? " code-block-wrap" : ""}`} dir="ltr">
      <header>
        <span>{language || "text"}</span>
        {diagram && (
          <button onClick={() => setShowSource((value) => !value)} aria-pressed={showSource}>
            {showSource ? "Diagram" : "Source"}
          </button>
        )}
        {(!diagram || showSource) && (
          <button onClick={() => setWrap((value) => !value)} aria-pressed={wrap}>
            {wrap ? "No wrap" : "Wrap"}
          </button>
        )}
        {!streaming && (
          <button
            onClick={() =>
              void openInCanvas({
                title: language ? `${language} snippet` : "Snippet",
                content: value,
                language: language || "text",
              })
            }
            title="Edit and keep versions of this block in a canvas"
          >
            Canvas
          </button>
        )}
        <button onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
      </header>
      {diagram && !showSource ? (
        <Suspense fallback={<p className="mermaid-loading">Drawing diagram…</p>}>
          <MermaidDiagram code={value} />
        </Suspense>
      ) : (
        source
      )}
    </div>
  );
}

/** The text of a hast subtree (what `pre > code` holds before rendering). */
function hastText(node: { type: string; value?: string; children?: unknown[] }): string {
  if (node.type === "text") return node.value ?? "";
  return (node.children ?? [])
    .map((child) => hastText(child as { type: string; value?: string; children?: unknown[] }))
    .join("");
}

/** Fenced blocks (the last may still be open) and inline code: left as written. */
const CODE = /(```[\s\S]*?(?:```|$)|`[^`\n]+`)/;

/** `[3]` as a link to its citation, except in code (`rows[3]`) or a link already. */
function linkifyCitations(value: string): string {
  return value
    .split(CODE)
    .map((part, index) =>
      index % 2 === 0 ? part.replace(/\[(\d+)\](?!\()/g, "[$&](#citation-$1)") : part,
    )
    .join("");
}

interface HighlightedToken {
  content: string;
  color?: string;
  fontStyle?: number;
}

function tokenStyle(token: HighlightedToken): CSSProperties {
  const flags = token.fontStyle ?? 0;
  return {
    color: token.color,
    fontStyle: flags & 1 ? "italic" : undefined,
    fontWeight: flags & 2 ? 700 : undefined,
    textDecoration: flags & 4 ? "underline" : undefined,
  };
}
