import type { LocalModelSettings } from "../../api/types";
import { NumberRow, SelectRow, ToggleRow, type DraftProps } from "./rows";

const DEFAULTS: LocalModelSettings = {
  start_ollama: true,
  use_integrated_gpu: true,
  load_on_start: true,
  context_window: 32_768,
  keep_loaded: "until_close",
  prepare_conversations: true,
  think_by_default: false,
};

/**
 * How Flow runs a model on this computer with Ollama (ADR-036). On a CPU the
 * wait for an answer is reading -- the weights from disk, then the prompt --
 * and each of these settings takes some of that reading off a message's path.
 */
export function LocalModelSection({ draft, setDraft }: DraftProps) {
  const local = { ...DEFAULTS, ...draft.local_models };
  const patch = (next: Partial<LocalModelSettings>) =>
    setDraft({ ...draft, local_models: { ...local, ...next } });

  return (
    <div className="settings-stack local-model-settings">
      <h4 className="settings-subhead">Local model (Ollama)</h4>
      <ToggleRow
        label="Start Ollama when it is not running"
        checked={local.start_ollama}
        onChange={(start_ollama) => patch({ start_ollama })}
      />
      <ToggleRow
        label="Use the integrated GPU when Flow starts Ollama"
        checked={local.use_integrated_gpu}
        onChange={(use_integrated_gpu) => patch({ use_integrated_gpu })}
      />
      <p className="settings-hint">
        Ollama leaves integrated GPUs off. On an Intel Arc it reads a prompt about four times as
        fast as the CPU. A computer that also has a discrete GPU runs the model on that one. It
        applies to an Ollama that Flow starts, not to the Ollama app.
      </p>
      <ToggleRow
        label="Load the model when Flow starts"
        checked={local.load_on_start}
        onChange={(load_on_start) => patch({ load_on_start })}
      />
      <NumberRow
        label="Context window for models on this computer (tokens)"
        value={local.context_window}
        min={1024}
        max={10_000_000}
        onChange={(context_window) => patch({ context_window })}
      />
      <p className="settings-hint">
        How much of a task the model can read at once. Ollama sets memory aside for all of it, used
        or not, so a larger one takes more memory and can make every answer slower. 32,768 suits
        most computers. Cloud models are not affected.
      </p>
      <SelectRow
        label="Keep the model loaded"
        value={local.keep_loaded}
        options={["until_close", "until_unloaded", "30m", "5m"]}
        labels={{
          until_close: "Until Flow closes",
          until_unloaded: "Until I unload it",
          "30m": "30 minutes after its last use",
          "5m": "5 minutes after its last use",
        }}
        onChange={(value) => patch({ keep_loaded: value as LocalModelSettings["keep_loaded"] })}
      />
      <ToggleRow
        label="Read an open task or session into the model ahead of the next message"
        checked={local.prepare_conversations}
        onChange={(prepare_conversations) => patch({ prepare_conversations })}
      />
      <ToggleRow
        label="Let models that can think do so by default"
        checked={local.think_by_default}
        onChange={(think_by_default) => patch({ think_by_default })}
      />
      <p className="settings-hint">
        Thinking makes a local model reason before it answers, which on a CPU is most of the wait.
        With this off, Thinking in the ＋ menu of the message box turns it on for one task or
        session.
      </p>
    </div>
  );
}
