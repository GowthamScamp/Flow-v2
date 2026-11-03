import { describe, expect, it } from "vitest";
import type { ToolCard } from "../store/session";
import { toolChange, toolVerb } from "./toolLine";

function card(name: string, args: Record<string, unknown>, status: ToolCard["status"] = "ok") {
  return { kind: "tool", id: "1", toolCallId: "c", name, args, status } satisfies ToolCard;
}

describe("one-line tool rows", () => {
  it("names tools as verbs, and leaves others as they are", () => {
    expect(toolVerb("edit_file")).toBe("Edit");
    expect(toolVerb("web_search")).toBe("web_search");
  });

  it("counts an edit's lines", () => {
    expect(toolChange(card("edit_file", { old_string: "a\nb", new_string: "a\nb\nc\nd\n" }))).toBe(
      "+4 −2",
    );
  });

  it("counts a line hunk from its range", () => {
    expect(toolChange(card("edit_file", { start_line: 3, end_line: 5, new_string: "x" }))).toBe(
      "+1 −3",
    );
  });

  it("counts a new file's lines", () => {
    expect(toolChange(card("write_file", { content: "a\nb\n" }))).toBe("+2");
  });

  it("says nothing of an edit that did not land", () => {
    expect(toolChange(card("edit_file", { old_string: "a", new_string: "b" }, "error"))).toBeNull();
  });

  it("says nothing of a tool that changes nothing", () => {
    expect(toolChange(card("read_file", { file_path: "a" }))).toBeNull();
  });
});
