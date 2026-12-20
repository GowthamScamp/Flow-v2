import { Lightbulb } from "lucide-react";
import { backend } from "../api/client";
import { thinkingOn, useConversationModel } from "../store/conversationModel";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";

/**
 * The composer's Think toggle (ADR-036). A local model that can reason does so
 * only when asked: on a CPU the thinking is most of the wait for an answer.
 * Shown only for a model that can both think and be told not to.
 *
 * The choice rides on the next prompt (B-121). It used to be saved and then
 * the conversation reconnected, which cleared and replayed the transcript on
 * every click. Both states have the same box, so only the colour changes.
 */

// Saves go one at a time, in click order: sent together, two quick clicks could
// land the other way round and reopen the conversation with the wrong choice.
let saving: Promise<void> = Promise.resolve();

/** Whether Think can be switched here, whether it is on, and the switch. */
export function useThinkToggle(): { visible: boolean; on: boolean; toggle: () => Promise<void> } {
  const model = useConversationModel();
  const sessionId = useSession((state) => state.sessionId);
  const on = model.canThink && thinkingOn(model, Boolean(sessionId));

  async function toggle() {
    const next = !on;
    if (!sessionId) {
      // Sent when the conversation is created, with its first message.
      model.update({ pendingThinking: next });
      return;
    }
    const previous = model.settings;
    const settings = { ...(previous ?? {}), thinking: next };
    // At once: the next prompt carries the choice whatever the save does.
    model.update({ settings });
    saving = saving.then(async () => {
      try {
        // Kept for the next time the conversation is opened.
        await backend.updateSession(sessionId, { settings });
      } catch (cause) {
        // A choice made since stands, and its own save follows this one.
        if (useConversationModel.getState().settings !== settings) return;
        model.update({ settings: previous });
        toast({
          level: "error",
          title: "Could not change Think",
          message: cause instanceof Error ? cause.message : String(cause),
        });
      }
    });
    await saving;
  }

  return { visible: model.canThink, on, toggle };
}

/** The Think chip beside ＋ (shown while it is on; ＋ holds the switch). */
export function ThinkToggle() {
  const { visible, on, toggle } = useThinkToggle();
  if (!visible) return null;

  return (
    <button
      type="button"
      className={`composer-tool composer-think${on ? " on" : ""}`}
      onClick={() => void toggle()}
      aria-pressed={on}
      title={
        on
          ? "Thinking is on: the model reasons before it answers, which takes longer."
          : "Thinking is off, for faster answers. Turn it on for harder questions."
      }
    >
      <Lightbulb aria-hidden size={15} />
      <span>Think</span>
    </button>
  );
}
