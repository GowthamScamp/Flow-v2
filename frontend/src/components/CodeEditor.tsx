import { useEffect, useMemo, useRef, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import type { Extension } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { useDarkTheme } from "../hooks/useDarkTheme";

/** A place to show: the line, and a number that tells two requests apart. */
export interface RevealLine {
  line: number;
  nonce: number;
}

interface Props {
  path: string;
  value: string;
  onChange: (value: string) => void;
  onSave: () => void;
  /**
   * Which document this is, when the path does not say (every canvas is
   * `canvas.md`). Two documents never share an editor: see below.
   */
  documentKey?: string;
  /** Scroll to a line and put the cursor on it. */
  reveal?: RevealLine | null;
  onRevealed?: () => void;
}

/** Where the reader was in each document, for coming back to its tab. */
const places = new Map<string, { head: number; top: number }>();
const MAX_PLACES = 200;

function rememberPlace(key: string, view: EditorView): void {
  places.delete(key);
  places.set(key, { head: view.state.selection.main.head, top: view.scrollDOM.scrollTop });
  if (places.size > MAX_PLACES) places.delete(places.keys().next().value as string);
}

const BASIC_SETUP = {
  autocompletion: true,
  bracketMatching: true,
  closeBrackets: true,
  foldGutter: true,
  highlightActiveLine: true,
  highlightSelectionMatches: true,
  lineNumbers: true,
  searchKeymap: true,
};

export function CodeEditor({
  path,
  value,
  onChange,
  onSave,
  documentKey = path,
  reveal,
  onRevealed,
}: Props) {
  const dark = useDarkTheme();
  const [language, setLanguage] = useState<Extension[]>([]);
  const [created, setCreated] = useState<{ key: string; view: EditorView } | null>(null);
  // Null between two documents: the editor on hand is still the last one's.
  const view = created?.key === documentKey ? created.view : null;
  const revealedRef = useRef(onRevealed);
  revealedRef.current = onRevealed;

  useEffect(() => {
    let active = true;
    setLanguage([]);
    void languageExtensions(path).then((next) => {
      if (active) setLanguage(next);
    });
    return () => {
      active = false;
    };
  }, [path]);

  // One array per change of language or path: a new one on every keystroke
  // makes CodeMirror rebuild its whole configuration each time.
  const extensions = useMemo(
    () => [
      ...language,
      EditorView.contentAttributes.of({ spellcheck: "false", "aria-label": `Edit ${path}` }),
    ],
    [language, path],
  );

  useEffect(() => {
    if (!view || !reveal) return;
    const line = view.state.doc.line(Math.min(Math.max(1, reveal.line), view.state.doc.lines));
    view.dispatch({
      selection: { anchor: line.from },
      effects: EditorView.scrollIntoView(line.from, { y: "center" }),
    });
    view.focus();
    revealedRef.current?.();
  }, [view, reveal]);

  // Where the reader is, noted as it changes: by the time an editor unmounts it
  // is out of the page, where nothing has a scroll position.
  useEffect(() => {
    if (!view) return;
    const note = () => rememberPlace(documentKey, view);
    view.scrollDOM.addEventListener("scroll", note, { passive: true });
    view.dom.addEventListener("keyup", note);
    view.dom.addEventListener("pointerup", note);
    return () => {
      view.scrollDOM.removeEventListener("scroll", note);
      view.dom.removeEventListener("keyup", note);
      view.dom.removeEventListener("pointerup", note);
    };
  }, [view, documentKey]);

  return (
    <div
      className="code-editor-host"
      onKeyDownCapture={(event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
          event.preventDefault();
          onSave();
        }
      }}
    >
      <CodeMirror
        // An editor per document. Shared, the one before stayed in the undo
        // history: Ctrl+Z after changing tabs put the other file's text into
        // this one, and the next save wrote it there.
        key={documentKey}
        basicSetup={BASIC_SETUP}
        extensions={extensions}
        height="100%"
        onChange={onChange}
        theme={dark ? "dark" : "light"}
        value={value}
        onCreateEditor={(editor) => {
          const place = places.get(documentKey);
          if (place) {
            editor.dispatch({
              selection: { anchor: Math.min(place.head, editor.state.doc.length) },
            });
            window.requestAnimationFrame(() => {
              editor.scrollDOM.scrollTop = place.top;
            });
          }
          setCreated({ key: documentKey, view: editor });
        }}
      />
    </div>
  );
}

async function languageExtensions(path: string): Promise<Extension[]> {
  const extension = path.split(".").pop()?.toLowerCase() ?? "";
  if (["js", "jsx", "mjs", "cjs"].includes(extension)) {
    const { javascript } = await import("@codemirror/lang-javascript");
    return [javascript({ jsx: extension === "jsx" })];
  }
  if (["ts", "tsx", "mts", "cts"].includes(extension)) {
    const { javascript } = await import("@codemirror/lang-javascript");
    return [javascript({ jsx: extension === "tsx", typescript: true })];
  }
  if (extension === "py" || extension === "pyi") {
    const { python } = await import("@codemirror/lang-python");
    return [python()];
  }
  if (["json", "jsonc"].includes(extension)) {
    const { json } = await import("@codemirror/lang-json");
    return [json()];
  }
  if (["md", "mdx", "markdown"].includes(extension)) {
    const { markdown } = await import("@codemirror/lang-markdown");
    return [markdown()];
  }
  if (["html", "htm", "vue", "svelte"].includes(extension)) {
    const { html } = await import("@codemirror/lang-html");
    return [html()];
  }
  if (["css", "scss", "sass", "less"].includes(extension)) {
    const { css } = await import("@codemirror/lang-css");
    return [css()];
  }
  if (extension === "rs") {
    const { rust } = await import("@codemirror/lang-rust");
    return [rust()];
  }
  if (extension === "go") {
    const { go } = await import("@codemirror/lang-go");
    return [go()];
  }
  if (["java", "kt", "kts"].includes(extension)) {
    const { java } = await import("@codemirror/lang-java");
    return [java()];
  }
  if (["c", "h", "cc", "cpp", "cxx", "hpp", "hh", "hxx", "ino"].includes(extension)) {
    const { cpp } = await import("@codemirror/lang-cpp");
    return [cpp()];
  }
  if (extension === "sql") {
    const { sql } = await import("@codemirror/lang-sql");
    return [sql()];
  }
  if (["yaml", "yml"].includes(extension)) {
    const { yaml } = await import("@codemirror/lang-yaml");
    return [yaml()];
  }
  if (["xml", "svg", "xsd", "xsl", "csproj", "plist", "xaml"].includes(extension)) {
    const { xml } = await import("@codemirror/lang-xml");
    return [xml()];
  }
  return [];
}
