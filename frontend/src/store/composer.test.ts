import { beforeEach, describe, expect, it, vi } from "vitest";
import { useComposer } from "./composer";

describe("composer drafts", () => {
  beforeEach(() => {
    localStorage.clear();
    useComposer.setState({ context: "draft:coding", draft: "" });
  });

  it("keeps drafts isolated by mode and conversation", () => {
    useComposer.getState().setDraft("coding draft");
    useComposer.getState().setContext("draft:research");
    expect(useComposer.getState().draft).toBe("");

    useComposer.getState().setDraft("research draft");
    useComposer.getState().setContext("session:session-1");
    useComposer.getState().setDraft("session draft");

    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("coding draft");
    useComposer.getState().setContext("draft:research");
    expect(useComposer.getState().draft).toBe("research draft");
  });

  it("keeps the in-memory draft when browser storage is unavailable", () => {
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });

    expect(() => useComposer.getState().setDraft("still here")).not.toThrow();
    expect(useComposer.getState().draft).toBe("still here");
    write.mockRestore();
  });
});
