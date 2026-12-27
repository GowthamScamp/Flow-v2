import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { useApp } from "./app";
import { addToDraft, useComposer } from "./composer";
import { useFollowups } from "./followups";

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

describe("with history off (B-325)", () => {
  const history = (retain_history: boolean) =>
    useApp.setState({ bootstrap: { settings: { privacy: { retain_history } } } as Bootstrap });

  beforeEach(() => {
    localStorage.clear();
    history(true);
    useComposer.setState({ context: "draft:coding", draft: "" });
  });
  afterEach(() => useApp.setState({ bootstrap: null }));

  it("stores no draft, and keeps each task's for this window", () => {
    history(false);
    useComposer.getState().setDraft("typed here");
    useComposer.getState().setContext("session:other");
    useComposer.getState().setDraft("and there");
    expect(localStorage).toHaveLength(0);
    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("typed here");
    useComposer.getState().clearDraft();
    useComposer.getState().setContext("session:other");
    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("");
  });

  it("takes stored drafts and queues away when it is switched off", () => {
    useComposer.getState().setDraft("typed before");
    useComposer.getState().setContext("session:s 1");
    useFollowups.getState().enqueue("s 1", "then this");
    localStorage.setItem("flow:theme", "dark");
    expect(localStorage).toHaveLength(3);

    history(false);

    expect(Object.keys(localStorage)).toEqual(["flow:theme"]);
    useComposer.getState().setContext("draft:coding");
    expect(useComposer.getState().draft).toBe("typed before");
    expect(useFollowups.getState().hydrate("s 1")).toMatchObject([{ text: "then this" }]);
    useFollowups.getState().enqueue("s 1", "and that");
    expect(Object.keys(localStorage)).toEqual(["flow:theme"]);
  });
});
