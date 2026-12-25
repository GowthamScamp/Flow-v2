import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { ToolCard } from "../store/session";
import { TOOL_VERBS, toolChange, toolTarget, toolVerb } from "./toolLine";

function card(name: string, args: Record<string, unknown>, status: ToolCard["status"] = "ok") {
  return { kind: "tool", id: "1", toolCallId: "c", name, args, status } satisfies ToolCard;
}

describe("one-line tool rows", () => {
  it("names every tool in words, including one it does not know", () => {
    expect(toolVerb("edit_file")).toBe("Edit");
    expect(toolVerb("web_search")).toBe("Search the web");
    expect(toolVerb("some_new_tool")).toBe("Some new tool");
  });

  it("has a verb for every tool the backend registers", () => {
    const tools = resolve(process.cwd(), "../backend/app/tools");
    const registered = readdirSync(tools, { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".py"))
      .flatMap((file) => [
        ...readFileSync(resolve(tools, file), "utf8").matchAll(/^ {4}name = "([a-z_]+)"/gm),
      ])
      .map((match) => match[1]);
    expect(registered.length).toBeGreaterThan(25);
    // `echo` only ever runs in the backend's own tests.
    expect(registered.filter((name) => name !== "echo" && !(name in TOOL_VERBS))).toEqual([]);
  });

  it("says what a call was about, and never what was typed into an app", () => {
    expect(toolTarget("read_file", { file_path: "src/a.ts" })).toBe("src/a.ts");
    expect(toolTarget("grep", { path: "src", pattern: "TODO" })).toBe("TODO");
    expect(toolTarget("git", { action: "diff", path: "src/a.ts" })).toBe("diff src/a.ts");
    expect(toolTarget("plan", { steps: [1, 2] })).toBe("2 steps");
    expect(toolTarget("synthesize", { draft_markdown: "# All of it" })).toBe("");
    expect(toolTarget("computer_act", { window: "w1", action: "double_click", text: "x" })).toBe(
      "double click",
    );
    expect(toolTarget("browser_act", { ref: "e2", action: "type", text: "secret" })).toBe("type");
  });

  it("counts an edit's lines", () => {
    expect(toolChange(card("edit_file", { old_string: "a\nb", new_string: "a\nb\nc\nd\n" }))).toBe(
      "+4 −2",
    );
  });

  it("counts every edit of a step that makes several", () => {
    const edits = [
      { old_string: "a", new_string: "a\nb\n" },
      { old_string: "c\nd\ne", new_string: "" },
    ];
    expect(toolChange(card("edit_file", { file_path: "x", edits }))).toBe("+2 −4");
  });

  it("gives no numbers when the user changed the edit before approving it", () => {
    const edits = [
      { old_string: "a", new_string: "b" },
      { old_string: "c", new_string: "d" },
    ];
    const kept = {
      ...card("edit_file", { edits }),
      result: "Edited x (sha256 1). The user changed this edit before approving it. This is …",
    };
    expect(toolChange(kept)).toBeNull();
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
