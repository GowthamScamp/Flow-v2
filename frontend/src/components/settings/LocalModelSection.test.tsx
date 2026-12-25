import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../../api/types";
import { LocalModelSection } from "./LocalModelSection";

type Settings = Bootstrap["settings"];

describe("LocalModelSection", () => {
  it("has a context window of its own, for models on this computer", () => {
    // Saved before it existed: the other limit was the only one.
    const draft = { agent: { context_window: 123_333 } } as unknown as Settings;
    const setDraft = vi.fn();
    render(<LocalModelSection draft={draft} setDraft={setDraft} />);
    const field = screen.getByLabelText("Context window for models on this computer (tokens)");
    expect(field).toHaveValue(32_768);

    fireEvent.change(field, { target: { value: "65536" } });

    const changed = setDraft.mock.calls.at(-1)![0] as Settings;
    expect(changed.local_models?.context_window).toBe(65_536);
    // Cloud models keep theirs.
    expect(changed.agent.context_window).toBe(123_333);
  });
});
