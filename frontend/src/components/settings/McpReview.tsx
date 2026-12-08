import { useState } from "react";
import { Send } from "lucide-react";
import type { McpDiscovery, McpPermission } from "../../api/types";

const PERMISSIONS: { value: McpPermission; label: string }[] = [
  { value: "always", label: "Always" },
  { value: "ask", label: "Ask" },
  { value: "block", label: "Block" },
];

const CHANGE_LABEL = { new: "New", changed: "Changed", unchanged: "" } as const;

/**
 * What a check found: each tool with what it says it does, whether it sends or
 * changes something outside Flow, and Always / Ask / Block. Accepting sends
 * back exactly the pins this check returned, so a server that changed again
 * after you looked is not approved unseen.
 */
export function McpReview({
  discovery,
  busy,
  onAccept,
  onCancel,
}: {
  discovery: McpDiscovery;
  busy: boolean;
  onAccept: (permissions: Record<string, McpPermission>) => void;
  onCancel: () => void;
}) {
  const tools = discovery.tools ?? [];
  const removed = discovery.removed ?? [];
  const [chosen, setChosen] = useState<Record<string, McpPermission>>(() =>
    Object.fromEntries(tools.map((tool) => [tool.name, tool.permission])),
  );
  const added = tools.filter((tool) => tool.change === "new").length;
  const changed = tools.filter((tool) => tool.change === "changed").length;

  return (
    <section className="mcp-review" aria-labelledby="mcp-review-title">
      <header>
        <strong id="mcp-review-title">{discovery.changed ? "Review changes" : "Its tools"}</strong>
        <small>
          {discovery.changed
            ? [
                added && `${added} new`,
                changed && `${changed} changed`,
                removed.length && `${removed.length} removed`,
              ]
                .filter(Boolean)
                .join(" · ") || "The server changed since you last looked."
            : `${tools.length} tool${tools.length === 1 ? "" : "s"}. Choose what each may do.`}
        </small>
      </header>
      {tools.length === 0 && <p className="settings-hint">This server offers no tools.</p>}
      <ul className="mcp-tools">
        {tools.map((tool) => {
          const value = chosen[tool.name] ?? tool.permission;
          const label = tool.title || tool.name;
          return (
            <li key={tool.name} className="mcp-tool">
              <div className="mcp-tool-text">
                <strong>
                  {label}
                  {tool.change !== "unchanged" && (
                    <span className="mcp-change">{CHANGE_LABEL[tool.change]}</span>
                  )}
                  {tool.acts_outward && (
                    <span className="mcp-outward">
                      <Send aria-hidden size={11} />
                      Sends or changes
                    </span>
                  )}
                </strong>
                {tool.title && tool.title !== tool.name && <code>{tool.name}</code>}
                <small>{tool.description || "No description."}</small>
                {tool.change === "changed" &&
                  tool.previous_description &&
                  tool.previous_description !== tool.description && (
                    <small className="mcp-previous">Was: {tool.previous_description}</small>
                  )}
                {tool.acts_outward && value === "always" && (
                  <small className="mcp-previous">
                    It sends or changes something, so it still asks each time.
                  </small>
                )}
              </div>
              <label className="mcp-permission">
                <span className="sr-only">What {label} may do</span>
                <select
                  value={value}
                  onChange={(event) =>
                    setChosen({ ...chosen, [tool.name]: event.target.value as McpPermission })
                  }
                >
                  {PERMISSIONS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
            </li>
          );
        })}
      </ul>
      {removed.length > 0 && (
        <div className="mcp-removed">
          <strong>No longer offered</strong>
          <ul>
            {removed.map((tool) => (
              <li key={tool.name}>
                {tool.title || tool.name}
                {tool.description && <small> · {tool.description}</small>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="card-actions">
        <button type="button" className="quiet-action" onClick={onCancel} disabled={busy}>
          Not now
        </button>
        <button
          type="button"
          className="primary-action"
          disabled={busy}
          onClick={() => onAccept(chosen)}
        >
          {busy ? "Saving…" : discovery.changed ? "Accept the changes" : "Use these tools"}
        </button>
      </div>
    </section>
  );
}
