import { beforeEach, describe, expect, it, vi } from "vitest";
import { addToDraft, useComposer } from "./composer";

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

  it("keeps each task's draft while storage takes nothing more", () => {
    useComposer.getState().setDraft("stored before");
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    useComposer.getState().setDraft("typed since");
    useComposer.getState().setContext("session:other");
    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("typed since");
    write.mockRestore();

    // Cleared once it is sent, wherever it was kept.
    useComposer.getState().clearDraft();
    useComposer.getState().setContext("session:other");
    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("");
  });

  it("puts an idea ahead of the draft another box already holds, once", () => {
    useComposer.getState().setContext("draft:research");
    useComposer.getState().setDraft("my own question");
    useComposer.getState().setContext("draft:coding");
    addToDraft("draft:research", "An idea");
    addToDraft("draft:research", "An idea");
    useComposer.getState().setContext("draft:research");
    expect(useComposer.getState().draft).toBe("An idea\n\nmy own question");
    useComposer.getState().setContext("draft:coding");
    addToDraft("draft:research", "An");
    useComposer.getState().setContext("draft:research");
    expect(useComposer.getState().draft).toBe("An\n\nAn idea\n\nmy own question");
  });
});
