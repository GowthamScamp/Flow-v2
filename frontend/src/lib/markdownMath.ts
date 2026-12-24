import { useEffect, useState } from "react";
import type { Options } from "react-markdown";

/**
 * Math in model output, loaded only when an answer contains some.
 *
 * KaTeX and its stylesheet are a few hundred KB; most answers have no math, so
 * they are fetched on first need and kept. The plugins run *after*
 * rehype-sanitize: sanitizing keeps the `language-math` class remark-math puts
 * on math, and KaTeX then renders from that text with `trust: false` (no
 * `\href`, `\htmlClass` or other HTML escapes), so no unsanitized model markup
 * ever reaches the page.
 */
export interface MathPlugins {
  remark: NonNullable<Options["remarkPlugins"]>;
  rehype: NonNullable<Options["rehypePlugins"]>;
}

let loaded: MathPlugins | null = null;
let loading: Promise<MathPlugins> | null = null;

export function loadMath(): Promise<MathPlugins> {
  if (loaded) return Promise.resolve(loaded);
  loading ??= Promise.all([
    import("remark-math"),
    import("rehype-katex"),
    import("katex/dist/katex.min.css"),
  ]).then(([remarkMath, rehypeKatex]) => {
    loaded = {
      // Single dollars are normalised to doubles first (normalizeMath), so
      // prices like "$5 and $10" can never be read as math.
      remark: [[remarkMath.default, { singleDollarTextMath: false }]],
      rehype: [
        [
          rehypeKatex.default,
          { throwOnError: false, strict: "ignore", trust: false, maxExpand: 500 },
        ],
      ],
    };
    return loaded;
  });
  // A failed load is tried again by the next answer with math in it.
  loading.catch(() => {
    loading = null;
  });
  return loading;
}

const FENCE = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g;

/**
 * Rewrite the delimiters models use into the one remark-math reads.
 *
 * `\( … \)` and single `$…$` become inline `$$…$$`; `\[ … \]` becomes a display
 * block. A single-dollar pair counts as math only when it looks like math, the
 * rule pandoc uses: the opening `$` is not followed by a space or digit, the
 * closing one is not preceded by a space nor followed by a digit. Code spans
 * and fences are left exactly as written.
 */
export function normalizeMath(text: string): string {
  return text
    .split(FENCE)
    .map((part, index) => {
      if (index % 2 === 1) return part;
      return part
        .replace(/\\\[([\s\S]+?)\\\]/g, (_match, body: string) => `\n$$\n${body.trim()}\n$$\n`)
        .replace(/\\\(([\s\S]+?)\\\)/g, (_match, body: string) => `$$${body.trim()}$$`)
        .replace(
          /(^|[^$\\\w])\$(?![\s\d$])([^$\n]{1,300}?)(?<![\s\\])\$(?![\d$\w])/g,
          (_match, before: string, body: string) => `${before}$$${body}$$`,
        );
    })
    .join("");
}

export function hasMath(text: string): boolean {
  return text.includes("$$");
}

/** The math plugins once loaded, when this text needs them; null otherwise. */
export function useMathPlugins(text: string): MathPlugins | null {
  const needed = hasMath(text);
  const [plugins, setPlugins] = useState<MathPlugins | null>(loaded);
  useEffect(() => {
    if (!needed || plugins) return;
    let active = true;
    void loadMath()
      .then((result) => {
        if (active) setPlugins(result);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [needed, plugins]);
  return needed ? plugins : null;
}
