import { memo, useEffect, useMemo, useState, type CSSProperties } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { highlightCode, type HighlightedLine } from "../lib/syntaxHighlight";
import { streamingMarkdown } from "../lib/streamingMarkdown";

/** Standards-compliant, sanitized Markdown for model and report output. */
export function MarkdownMessage({
  text,
  onCitation,
  streaming = false,
}: {
  text: string;
  onCitation?: (number: number) => void;
  streaming?: boolean;
}) {
  const blocks = useMemo(() => (streaming ? streamingMarkdown(text) : null), [text, streaming]);
  return (
    <div className="markdown-message">
      {blocks ? (
        <>
          {blocks.settled.map((block, index) => (
            <MarkdownBody key={index} text={block} onCitation={onCitation} />
          ))}
          {blocks.tail && (
            <MarkdownBody
              key={blocks.settled.length}
              text={blocks.tail}
              onCitation={onCitation}
              streaming
            />
          )}
        </>
      ) : (
        <MarkdownBody text={text} onCitation={onCitation} />
      )}
    </div>
  );
}

const MarkdownBody = memo(function MarkdownBody({
  text,
  onCitation,
  streaming = false,
}: {
  text: string;
  onCitation?: (number: number) => void;
  streaming?: boolean;
}) {
  const markdown = useMemo(() => (onCitation ? linkifyCitations(text) : text), [onCitation, text]);
  const components = useMemo<Components>(
    () => ({
      pre: ({ children }) => <>{children}</>,
      // A wide table has to scroll inside its own box: the transcript scroller
      // cannot scroll sideways, and its rows are absolutely positioned, so an
      // over-wide table would simply be clipped.
      table: ({ children }) => (
        <div className="markdown-table-scroll">
          <table>{children}</table>
        </div>
      ),
      code: ({ className, children }) => {
        const match = /language-([\w-]+)/.exec(className ?? "");
        if (match) {
          return (
            <CodeBlock
              value={String(children).replace(/\n$/, "")}
              language={match[1]}
              streaming={streaming}
            />
          );
        }
        return <code>{children}</code>;
      },
      a: ({ href, children }) => {
        const citation = /^#citation-(\d+)$/.exec(href ?? "");
        if (citation && onCitation) {
          const number = Number(citation[1]);
          return (
            <button
              className="citation-link"
              onClick={() => onCitation(number)}
              aria-label={`Open citation ${number}`}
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
    [onCitation, streaming],
  );

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      rehypePlugins={[rehypeSanitize]}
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
  // The highlighted text is kept beside the tokens. Highlighting is async, so
  // by the time it lands `value` may already have grown; rendering those tokens
  // would silently drop the characters that arrived in between.
  const [highlight, setHighlight] = useState<{
    text: string;
    lines: HighlightedLine[];
  } | null>(null);

  useEffect(() => {
    let active = true;
    // Deliberately *not* cleared first — see the prefix logic below.
    // Always the dark palette: `.code-block` paints a fixed dark ground in both
    // themes, and light-theme tokens drawn on it (dark blue, dark grey) left
    // parameters and strings almost invisible in the light theme.
    const highlightNow = () => {
      void highlightCode(value, language, true)
        .then((lines) => {
          // `null` means the language has no grammar — render it as plain text.
          if (active) setHighlight(lines ? { text: value, lines } : null);
        })
        .catch(() => {
          if (active) setHighlight(null);
        });
    };
    const timer = streaming ? window.setTimeout(highlightNow, 120) : null;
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

  return (
    <div className="code-block">
      <header>
        <span>{language || "text"}</span>
        <button onClick={() => void copy()}>{copied ? "Copied" : "Copy"}</button>
      </header>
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
    </div>
  );
}

function linkifyCitations(value: string): string {
  return value
    .split("```")
    .map((part, index) =>
      index % 2 === 0 ? part.replace(/\[(\d+)\]/g, "[$&](#citation-$1)") : part,
    )
    .join("```");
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
