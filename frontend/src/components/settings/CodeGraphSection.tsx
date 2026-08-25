import { NumberRow, TextRow, ToggleRow, type DraftProps } from "./rows";

/** graphify code-knowledge-graph integration for coding workspaces. */
export function CodeGraphSection({ draft, setDraft }: DraftProps) {
  const graph = draft.code_graph;
  const patch = (next: Partial<typeof graph>) =>
    setDraft({ ...draft, code_graph: { ...graph, ...next } });

  return (
    <div className="settings-stack">
      <ToggleRow
        label="Enable the code knowledge graph"
        checked={graph.enabled}
        onChange={(enabled) => patch({ enabled })}
      />
      <p className="settings-hint">
        open Friday indexes an attached coding workspace with the external{" "}
        <code>graphify</code> CLI (<code>pip install graphifyy</code>) so the agent
        can answer structural questions — what calls what, what breaks if this
        changes — instead of grepping repeatedly. Indexing is local AST parsing
        only: builds run with credentials stripped from the environment, so nothing
        is sent to a model.
      </p>
      <TextRow
        label="graphify binary path (optional)"
        value={graph.binary_path ?? ""}
        onChange={(value) => patch({ binary_path: value.trim() ? value : null })}
        mono
      />
      <ToggleRow
        label="Build automatically when a workspace is attached"
        checked={graph.auto_build}
        onChange={(auto_build) => patch({ auto_build })}
      />
      <ToggleRow
        label="Update automatically after file edits"
        checked={graph.auto_update}
        onChange={(auto_update) => patch({ auto_update })}
      />
      <NumberRow
        label="Update debounce (seconds)"
        value={graph.update_debounce_seconds}
        min={5}
        max={600}
        onChange={(update_debounce_seconds) => patch({ update_debounce_seconds })}
      />
      <NumberRow
        label="Build timeout (seconds)"
        value={graph.build_timeout_seconds}
        min={30}
        max={3600}
        onChange={(build_timeout_seconds) => patch({ build_timeout_seconds })}
      />
      <div className="safety-callout">
        <strong>Where the graph lives</strong>
        <p>
          Each workspace keeps its graph in its own <code>graphify-out/</code>{" "}
          directory, which is graphify&apos;s convention. Add that directory to the
          repository&apos;s .gitignore — open Friday never edits your files to do
          it.
        </p>
      </div>
    </div>
  );
}
