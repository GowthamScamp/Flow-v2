import { beforeEach, describe, expect, it } from "vitest";
import {
  flushScroll,
  forgetSession,
  lastModeSession,
  modeFromPath,
  modeRoute,
  rememberModeSession,
  rememberScroll,
  savedScroll,
} from "./modeMemory";

describe("mode memory", () => {
  beforeEach(() => {
    forgetSession("s1");
    forgetSession("s2");
    localStorage.clear();
  });

  it("returns to each mode's last conversation, else its home", () => {
    expect(modeRoute("chat")).toBe("/chat");
    rememberModeSession("chat", "s1");
    rememberModeSession("research", "s2");

    expect(modeRoute("chat")).toBe("/chat/s1");
    expect(modeRoute("research")).toBe("/research/s2");
    expect(modeRoute("coding")).toBe("/coding");
  });

  it("forgets a deleted conversation, including an unflushed scroll position", () => {
    rememberModeSession("chat", "s1");
    rememberScroll("s1", { top: 300, atBottom: false });

    forgetSession("s1");

    expect(lastModeSession("chat")).toBeNull();
    expect(savedScroll("s1")).toBeNull();
  });

  it("keeps scroll positions across a flush", () => {
    rememberScroll("s2", { top: 120, atBottom: false });
    flushScroll();

    expect(savedScroll("s2")).toEqual({ top: 120, atBottom: false });
  });

  it("reads the mode from a route", () => {
    expect(modeFromPath("/research/abc")).toBe("research");
    expect(modeFromPath("/settings/providers")).toBeNull();
    expect(modeFromPath("/")).toBeNull();
  });
});
