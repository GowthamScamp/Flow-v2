import { Lightbulb } from "lucide-react";
import { useState } from "react";
import { backend } from "../api/client";
import { thinkingOn, useConversationModel } from "../store/conversationModel";
import { useSession } from "../store/session";

/**
 * The composer's Think toggle (ADR-036). A local model that can reason does so
 * only when asked: on a CPU the thinking is most of the wait for an answer.
 * Shown only for a model that can both think and be told not to.
 */
export function ThinkToggle() {
  const model = useConversationModel();
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const resumeSession = useSession((state) => state.resumeSession);
  const [saving, setSaving] = useState(false);
  if (!model.canThink) return null;
  const on = thinkingOn(model, Boolean(sessionId));

  async function toggle() {
    const next = !on;
    if (!sessionId) {
      // Sent when the conversation is created, with its first message.
      model.update({ pendingThinking: next });
      return;
    }
    const settings = { ...(model.settings ?? {}), thinking: next };
    setSaving(true);
    try {
      await backend.updateSession(sessionId, { settings });
      model.update({ settings });
      // A conversation's model options are fixed when it connects.
      resumeSession(sessionId);
    } finally {
      setSaving(false);
    }
  }

  return (
    <button
      className={`composer-tool composer-think ${on ? "on" : ""}`}
      onClick={() => void toggle()}
      disabled={busy || saving}
      aria-pressed={on}
      title={
        on
          ? "Thinking is on: the model reasons before it answers, which takes longer."
          : "Thinking is off, for faster answers. Turn it on for harder questions."
      }
    >
      <Lightbulb aria-hidden size={16} />
      <span>Think</span>
    </button>
  );
}
