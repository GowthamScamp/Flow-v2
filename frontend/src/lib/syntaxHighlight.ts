import type { HighlighterCore, LanguageInput, ThemedToken } from "shiki/core";

type LanguageModule = { default: LanguageInput };
type LanguageLoader = () => Promise<LanguageModule>;

/**
 * Deliberately bounded language catalog for agent output.
 *
 * Every import is a concrete split point. Avoid importing `shiki` or
 * `shiki/langs`: both expose the complete bundled grammar map and make Vite
 * emit hundreds of language chunks even when a user never opens a code block.
 */
const LANGUAGE_LOADERS = {
  javascript: () => import("shiki/dist/langs/javascript.mjs"),
  typescript: () => import("shiki/dist/langs/typescript.mjs"),
  jsx: () => import("shiki/dist/langs/jsx.mjs"),
  tsx: () => import("shiki/dist/langs/tsx.mjs"),
  python: () => import("shiki/dist/langs/python.mjs"),
  shellscript: () => import("shiki/dist/langs/shellscript.mjs"),
  powershell: () => import("shiki/dist/langs/powershell.mjs"),
  batch: () => import("shiki/dist/langs/batch.mjs"),
  json: () => import("shiki/dist/langs/json.mjs"),
  jsonc: () => import("shiki/dist/langs/jsonc.mjs"),
  yaml: () => import("shiki/dist/langs/yaml.mjs"),
  toml: () => import("shiki/dist/langs/toml.mjs"),
  dotenv: () => import("shiki/dist/langs/dotenv.mjs"),
  markdown: () => import("shiki/dist/langs/markdown.mjs"),
  html: () => import("shiki/dist/langs/html.mjs"),
  xml: () => import("shiki/dist/langs/xml.mjs"),
  css: () => import("shiki/dist/langs/css.mjs"),
  sql: () => import("shiki/dist/langs/sql.mjs"),
  dockerfile: () => import("shiki/dist/langs/dockerfile.mjs"),
  diff: () => import("shiki/dist/langs/diff.mjs"),
  rust: () => import("shiki/dist/langs/rust.mjs"),
  go: () => import("shiki/dist/langs/go.mjs"),
  java: () => import("shiki/dist/langs/java.mjs"),
  kotlin: () => import("shiki/dist/langs/kotlin.mjs"),
  c: () => import("shiki/dist/langs/c.mjs"),
  cpp: () => import("shiki/dist/langs/cpp.mjs"),
  csharp: () => import("shiki/dist/langs/csharp.mjs"),
  php: () => import("shiki/dist/langs/php.mjs"),
  ruby: () => import("shiki/dist/langs/ruby.mjs"),
} satisfies Record<string, LanguageLoader>;

export type SupportedHighlightLanguage = keyof typeof LANGUAGE_LOADERS;
export type HighlightedLine = ThemedToken[];

const ALIASES: Record<string, string> = {
  js: "javascript",
  cjs: "javascript",
  mjs: "javascript",
  ts: "typescript",
  py: "python",
  sh: "shellscript",
  bash: "shellscript",
  shell: "shellscript",
  zsh: "shellscript",
  ps1: "powershell",
  bat: "batch",
  cmd: "batch",
  json5: "jsonc",
  yml: "yaml",
  md: "markdown",
  htm: "html",
  docker: "dockerfile",
  rs: "rust",
  golang: "go",
  kt: "kotlin",
  cs: "csharp",
  rb: "ruby",
};

/**
 * Highlighting runs on the main thread. Measured on a desktop CPU, TypeScript
 * takes about 0.75 s for 60,000 characters and 2.7 s for 200,000, during which
 * the window does not respond: past this, a block is plain text.
 */
const MAX_HIGHLIGHT_CHARACTERS = 60_000;

/**
 * A longer line is left plain, the rest of the block is not. One line's time
 * grows with the square of its length: a 10,000-character one (minified code,
 * an encoded file) took 4 s by itself.
 */
const MAX_LINE_CHARACTERS = 1_000;
let highlighterPromise: Promise<HighlighterCore> | null = null;
const languagePromises = new Map<SupportedHighlightLanguage, Promise<void>>();

export function resolveHighlightLanguage(language: string): SupportedHighlightLanguage | null {
  const raw = language.trim().toLowerCase();
  const normalized = ALIASES[raw] ?? raw;
  return Object.prototype.hasOwnProperty.call(LANGUAGE_LOADERS, normalized)
    ? (normalized as SupportedHighlightLanguage)
    : null;
}

/** Return null when highlighting is unsupported or unavailable; callers render text. */
export async function highlightCode(
  code: string,
  language: string,
  dark: boolean,
): Promise<HighlightedLine[] | null> {
  if (code.length > MAX_HIGHLIGHT_CHARACTERS) return null;
  const resolvedLanguage = resolveHighlightLanguage(language);
  if (!resolvedLanguage) return null;

  try {
    const highlighter = await getHighlighter();
    await ensureLanguage(highlighter, resolvedLanguage);
    return highlighter.codeToTokens(code, {
      lang: resolvedLanguage,
      theme: dark ? "github-dark" : "github-light",
      tokenizeMaxLineLength: MAX_LINE_CHARACTERS,
      // Comments in the dark palette were about 3.7:1 on a code box.
      ...(dark && { colorReplacements: { "#6a737d": "#8b949e" } }),
    }).tokens;
  } catch {
    // Highlighting is presentation-only. A grammar or engine failure must never
    // hide model output or turn an otherwise valid response into an error.
    return null;
  }
}

function getHighlighter(): Promise<HighlighterCore> {
  if (highlighterPromise) return highlighterPromise;
  const pending = Promise.all([
    import("shiki/core"),
    import("shiki/engine/javascript"),
    import("shiki/dist/themes/github-dark.mjs"),
    import("shiki/dist/themes/github-light.mjs"),
  ]).then(([core, engine, darkTheme, lightTheme]) =>
    core.createHighlighterCore({
      engine: engine.createJavaScriptRegexEngine(),
      themes: [darkTheme.default, lightTheme.default],
      langs: [],
      warnings: false,
    }),
  );
  highlighterPromise = pending;
  void pending.catch(() => {
    if (highlighterPromise === pending) highlighterPromise = null;
  });
  return pending;
}

async function ensureLanguage(
  highlighter: HighlighterCore,
  language: SupportedHighlightLanguage,
): Promise<void> {
  let pending = languagePromises.get(language);
  if (!pending) {
    pending = LANGUAGE_LOADERS[language]()
      .then((module) => highlighter.loadLanguage(module.default))
      .catch((error: unknown) => {
        languagePromises.delete(language);
        throw error;
      });
    languagePromises.set(language, pending);
  }
  await pending;
}
