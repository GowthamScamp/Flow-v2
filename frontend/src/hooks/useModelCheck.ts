import { useState } from "react";
import { backend } from "../api/client";
import { useApp } from "../store/app";

/**
 * Check that a model answers, then reload what the app knows about it.
 *
 * `last_health`, which decides whether a task can start, is written only by
 * this check, so it is always a click and never automatic: a check streams a
 * real reply, which costs a cloud key or a local model's memory. For Ollama the
 * backend starts the server first when Settings allows it, so the same check
 * is how "Start Ollama" works.
 *
 * Used by the sidebar's runtime row and the new-task screen's model card, so
 * both say the same thing about the same check.
 */
export function useModelCheck(providerId: string | undefined) {
  const refresh = useApp((state) => state.refresh);
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  async function check() {
    if (!providerId || checking) return;
    setChecking(true);
    setResult(null);
    try {
      const outcome = await backend.testProvider(providerId);
      setResult({ ok: outcome.ok, message: outcome.message });
    } catch (error) {
      setResult({ ok: false, message: error instanceof Error ? error.message : String(error) });
    } finally {
      setChecking(false);
      try {
        await refresh();
      } catch {
        /* the result above is what was asked for; a stale list can wait */
      }
    }
  }

  return { checking, result, check };
}
