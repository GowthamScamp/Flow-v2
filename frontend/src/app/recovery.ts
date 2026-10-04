import { lazy, type ComponentType, type LazyExoticComponent } from "react";
import { backend } from "../api/client";
import { useSession } from "../store/session";

type FailureKind = "error" | "unhandledrejection" | "component" | "chunk";
const recent = new Map<string, number>();
const ERROR_NAMES = new Set([
  "Error",
  "TypeError",
  "SyntaxError",
  "RangeError",
  "ReferenceError",
  "DOMException",
  "AbortError",
  "TimeoutError",
]);

export function isChunkFailure(error: unknown): boolean {
  return (
    error instanceof Error &&
    (error.name === "ChunkLoadError" ||
      /dynamically imported module|Loading chunk|module script/i.test(error.message))
  );
}

export async function loadWithRetry<T>(loader: () => Promise<T>): Promise<T> {
  try {
    return await loader();
  } catch (error) {
    if (!isChunkFailure(error)) throw error;
    return loader();
  }
}

export function lazyWithRetry<P extends object>(
  loader: () => Promise<{ default: ComponentType<P> }>,
): LazyExoticComponent<ComponentType<P>> {
  return lazy(() => loadWithRetry(loader));
}

export function reportRendererFailure(kind: FailureKind, error: unknown, surface: string): void {
  const name = error instanceof Error && ERROR_NAMES.has(error.name) ? error.name : "Error";
  const key = `${kind}:${name}:${surface}`;
  const now = Date.now();
  if (now - (recent.get(key) ?? -Infinity) < 2_000) return;
  recent.set(key, now);
  if (recent.size > 20) recent.delete(recent.keys().next().value ?? "");
  // Never send exception messages, stacks, URLs or application state: they can
  // contain conversation content. The backend correlates this bounded metadata.
  void Promise.resolve()
    .then(() => backend.reportClientError({ kind, name, surface }))
    .catch(() => undefined);
}

export function installRendererErrorHandlers(): () => void {
  function handle(kind: "error" | "unhandledrejection", event: Event, error: unknown) {
    event.preventDefault();
    reportRendererFailure(kind, error, "Application");
    useSession.setState((state) => ({
      notifications: [
        ...state.notifications,
        {
          type: "notification" as const,
          level: "error" as const,
          title: "Interface error",
          message: "An interface operation failed. Retry it or reload the workbench.",
        },
      ].slice(-20),
    }));
  }
  const onError = (event: ErrorEvent) => handle("error", event, event.error);
  const onRejection = (event: PromiseRejectionEvent) =>
    handle("unhandledrejection", event, event.reason);
  window.addEventListener("error", onError);
  window.addEventListener("unhandledrejection", onRejection);
  return () => {
    window.removeEventListener("error", onError);
    window.removeEventListener("unhandledrejection", onRejection);
    recent.clear();
  };
}
