import { ToggleRow, type DraftProps } from "./rows";

/** The workspace code graph (ADR-029): local tree-sitter parsing, no model. */
export function CodeGraphSection({ draft, setDraft }: DraftProps) {
  const graph = draft.code_graph;
  const patch = (next: Partial<typeof graph>) =>
    setDraft({ ...draft, code_graph: { ...graph, ...next } });

  return (
    <div className="settings-stack">
      <ToggleRow
        label="Enable the code graph"
        checked={graph.enabled}
        onChange={(enabled) => patch({ enabled })}
      />
      <p className="settings-hint">
        Flow parses an attached coding workspace into a graph of its files, symbols, imports and
        calls, so the agent can answer structural questions — what calls this, what breaks if it
        changes — instead of searching text repeatedly. Parsing is local (tree-sitter); nothing is
        sent to a model or over the network.
      </p>
      <ToggleRow
        label="Keep the graph current as files change"
        checked={graph.auto_update}
        onChange={(auto_update) => patch({ auto_update })}
      />
      <p className="settings-hint">
        With this off, the graph still picks up the agent&apos;s own edits; other changes arrive
        when you rebuild it from the Graph panel.
      </p>
      <ToggleRow
        label="Give the agent a map of the repository"
        checked={graph.repo_map}
        onChange={(repo_map) => patch({ repo_map })}
      />
      <p className="settings-hint">
        At the start of each coding conversation the agent receives the most connected files and
        their main definitions. It adds about 1,500 tokens to each request, and a small local model
        can take the list for the whole project and stop looking, so it starts off. The graph tool
        answers either way.
      </p>
      <div className="safety-callout">
        <strong>Where the graph lives</strong>
        <p>
          Each workspace&apos;s index is kept in this app&apos;s data folder, never inside the
          repository, so there is nothing to add to <code>.gitignore</code>.
        </p>
      </div>
    </div>
  );
}
