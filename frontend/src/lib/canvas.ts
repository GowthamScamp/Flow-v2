import { backend } from "../api/client";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";

/** Open text from the transcript as an editable, versioned canvas (4.11). */
export async function openInCanvas(input: {
  title: string;
  content: string;
  language: string;
}): Promise<void> {
  const sessionId = useSession.getState().sessionId;
  if (!sessionId) {
    toast({
      level: "error",
      title: "Send a message first: a canvas belongs to a task or session.",
    });
    return;
  }
  try {
    const record = await backend.createCanvas(sessionId, {
      ...input,
      language: input.language.replace(/[^A-Za-z0-9_+#.-]/g, "").slice(0, 40) || "text",
    });
    // In front: the newest first, the order the server lists them in.
    useSession.setState((state) => ({ artifacts: [record, ...state.artifacts] }));
    useApp.getState().setCanvasId(record.id);
    useApp.getState().setArtifactTab("canvas");
  } catch (cause) {
    toast({
      level: "error",
      title: "Could not open the canvas",
      message: cause instanceof Error ? cause.message : String(cause),
    });
  }
}

const EXTENSIONS: Record<string, string> = {
  markdown: "md",
  md: "md",
  python: "py",
  py: "py",
  typescript: "ts",
  ts: "ts",
  tsx: "tsx",
  javascript: "js",
  js: "js",
  jsx: "jsx",
  json: "json",
  html: "html",
  css: "css",
  rust: "rs",
  go: "go",
  java: "java",
  bash: "sh",
  sh: "sh",
  sql: "sql",
  yaml: "yaml",
  yml: "yaml",
  text: "txt",
};

export function canvasExtension(language: string): string {
  return EXTENSIONS[language.toLowerCase()] ?? "txt";
}
