import { useEffect, useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import type { Extension } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { useTheme } from "../store/theme";

interface Props {
  path: string;
  value: string;
  onChange: (value: string) => void;
  onSave: () => void;
}

export function CodeEditor({ path, value, onChange, onSave }: Props) {
  const theme = useTheme((state) => state.theme);
  const [extensions, setExtensions] = useState<Extension[]>([]);
  const dark =
    theme === "dark" ||
    (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);

  useEffect(() => {
    let active = true;
    setExtensions([]);
    void languageExtensions(path).then((value) => {
      if (active) setExtensions(value);
    });
    return () => {
      active = false;
    };
  }, [path]);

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
        aria-label={`Edit ${path}`}
        basicSetup={{
          autocompletion: true,
          bracketMatching: true,
          closeBrackets: true,
          foldGutter: true,
          highlightActiveLine: true,
          highlightSelectionMatches: true,
          lineNumbers: true,
          searchKeymap: true,
        }}
        extensions={[...extensions, EditorView.contentAttributes.of({ spellcheck: "false" })]}
        height="100%"
        onChange={onChange}
        theme={dark ? "dark" : "light"}
        value={value}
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
