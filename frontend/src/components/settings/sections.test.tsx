import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { AppSettings } from "../../api/types";
import { CodeGraphSection } from "./CodeGraphSection";
import { LimitSection } from "./LimitSection";
import { NumberRow, SelectRow, ToggleRow } from "./rows";

/**
 * The settings surface was one 874-line file with no test at all, which is how
 * it accumulated a nav that did not sync to the URL, a deep link that silently
 * fell back to Providers, and a theme preview that rendered five identical
 * swatches. These cover the sections carrying the newest configuration.
 */
function settings(over: Partial<AppSettings> = {}): AppSettings {
  return {
    code_graph: {
      enabled: true,
      binary_path: null,
      auto_build: true,
      auto_update: true,
      update_debounce_seconds: 30,
      build_timeout_seconds: 600,
    },
    agent: {
      max_turns: 40,
      context_window: 48_000,
      max_output_tokens: 4096,
      retry_count: 2,
    },
    ...over,
  } as unknown as AppSettings;
}

describe("CodeGraphSection", () => {
  it("reports a graph binary path through the draft", () => {
    const setDraft = vi.fn();
    render(<CodeGraphSection draft={settings()} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("graphify binary path (optional)"), {
      target: { value: "C:/tools/graphify.exe" },
    });

    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        code_graph: expect.objectContaining({ binary_path: "C:/tools/graphify.exe" }),
      })
    );
  });

  it("clears the path rather than storing whitespace", () => {
    // A blank string here would be a configured-but-empty override, which the
    // backend would then try to execute.
    const setDraft = vi.fn();
    render(<CodeGraphSection draft={settings()} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("graphify binary path (optional)"), {
      target: { value: "   " },
    });

    expect(setDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        code_graph: expect.objectContaining({ binary_path: null }),
      })
    );
  });

  it("tells the reader where the graph is written and to ignore it", () => {
    render(<CodeGraphSection draft={settings()} setDraft={vi.fn()} />);

    expect(screen.getByText(/graphify-out\//)).toBeInTheDocument();
    expect(screen.getByText(/\.gitignore/)).toBeInTheDocument();
  });

  it("keeps every other section of the draft intact", () => {
    const setDraft = vi.fn();
    const draft = settings();
    render(<CodeGraphSection draft={draft} setDraft={setDraft} />);

    fireEvent.click(screen.getByLabelText("Enable the code knowledge graph"));

    expect(setDraft.mock.calls[0][0].agent).toBe(draft.agent);
  });
});

describe("LimitSection", () => {
  it("edits one limit without disturbing the others", () => {
    const setDraft = vi.fn();
    render(<LimitSection draft={settings()} setDraft={setDraft} />);

    fireEvent.change(screen.getByLabelText("Provider retries"), {
      target: { value: "5" },
    });

    expect(setDraft.mock.calls[0][0].agent).toEqual({
      max_turns: 40,
      context_window: 48_000,
      max_output_tokens: 4096,
      retry_count: 5,
    });
  });
});

describe("settings rows", () => {
  it("ignores a non-numeric entry rather than writing NaN", () => {
    const onChange = vi.fn();
    render(<NumberRow label="Turns" value={4} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText("Turns"), { target: { value: "abc" } });

    expect(onChange).not.toHaveBeenCalled();
  });

  it("restores a select whose handler rejected the new value", async () => {
    // The <select> has already moved by the time a handler can ask the user to
    // confirm, and rejecting changes no state, so nothing re-renders to put it
    // back. See the comment on SelectRow.
    render(
      <SelectRow
        label="Mode"
        value="supervised"
        options={["supervised", "full"]}
        onChange={() => false}
      />
    );
    const select = screen.getByLabelText("Mode") as HTMLSelectElement;

    fireEvent.change(select, { target: { value: "full" } });
    await vi.waitFor(() => expect(select.value).toBe("supervised"));
  });

  it("reports a toggle as a boolean", () => {
    const onChange = vi.fn();
    render(<ToggleRow label="Enabled" checked={false} onChange={onChange} />);

    fireEvent.click(screen.getByLabelText("Enabled"));

    expect(onChange).toHaveBeenCalledWith(true);
  });
});
