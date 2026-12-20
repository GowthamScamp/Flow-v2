import { beforeEach, describe, expect, it } from "vitest";
import {
  appModeOf,
  draftRoute,
  flushScroll,
  forgetSession,
  homeRedirect,
  lastModeSession,
  legacyModeRedirect,
  modeFromPath,
  modeRoute,
  rememberModeSession,
  rememberScroll,
  savedScroll,
  sessionRoute,
} from "./modeMemory";

describe("mode memory", () => {
  beforeEach(() => {
    forgetSession("s1");
    forgetSession("s2");
    localStorage.clear();
  });

  it("returns to each mode's last task, else a new one", () => {
    expect(modeRoute("work")).toBe("/work/new");
    expect(modeRoute("coding")).toBe("/coding/new");
    rememberModeSession("work", "s1");
    rememberModeSession("coding", "s2");

    expect(modeRoute("work")).toBe("/work/s1");
    expect(modeRoute("coding")).toBe("/coding/s2");
  });

  it("reads a task 2.x remembered under Chat or Research as Work's", () => {
    localStorage.setItem("flow:mode-sessions", JSON.stringify({ research: "s2" }));
    expect(modeRoute("work")).toBe("/work/s2");
    localStorage.setItem("flow:mode-sessions", JSON.stringify({ chat: "s1", research: "s2" }));
    expect(modeRoute("work")).toBe("/work/s1");
  });

  it("forgets a deleted task, including an unflushed scroll position", () => {
    rememberModeSession("work", "s1");
    rememberScroll("s1", { top: 300, atBottom: false });

    forgetSession("s1");

    expect(lastModeSession("work")).toBeNull();
    expect(savedScroll("s1")).toBeNull();
  });

  it("keeps scroll positions across a flush", () => {
    rememberScroll("s2", { top: 120, atBottom: false });
    flushScroll();

    expect(savedScroll("s2")).toEqual({ top: 120, atBottom: false });
  });

  it("reads the mode from a route; a 2.x route names Work", () => {
    expect(modeFromPath("/work/abc")).toBe("work");
    expect(modeFromPath("/coding/abc")).toBe("coding");
    expect(modeFromPath("/research/abc")).toBe("work");
    expect(modeFromPath("/chat")).toBe("work");
    expect(modeFromPath("/settings/providers")).toBeNull();
    expect(modeFromPath("/")).toBeNull();
  });
});

describe("Work and Code routes", () => {
  it("files every stored mode under Work or Code", () => {
    expect(appModeOf("work")).toBe("work");
    expect(appModeOf("chat")).toBe("work");
    expect(appModeOf("research")).toBe("work");
    expect(appModeOf("coding")).toBe("coding");
    expect(appModeOf("skeleton")).toBe("coding");
    expect(appModeOf(undefined)).toBe("coding");
  });

  it("opens a stored task in the mode it belongs to", () => {
    expect(sessionRoute("chat", "s1")).toBe("/work/s1");
    expect(sessionRoute("research", "s1")).toBe("/work/s1");
    expect(sessionRoute("coding", "s1")).toBe("/coding/s1");
  });

  it("starts a new task, a research task or a session", () => {
    expect(draftRoute("work")).toBe("/work/new");
    expect(draftRoute("research")).toBe("/work/new?research=1");
    expect(draftRoute("coding", "p1")).toBe("/coding/new?in=p1");
  });

  it("redirects 2.x routes to Work, keeping the query", () => {
    expect(legacyModeRedirect("/chat/abc")).toBe("/work/abc");
    expect(legacyModeRedirect("/research/abc", "?settings=research")).toBe(
      "/work/abc?settings=research",
    );
    expect(legacyModeRedirect("/chat")).toBe("/work");
    expect(legacyModeRedirect("/research")).toBe("/work");
    expect(legacyModeRedirect("/research/new", "?in=p1")).toBe("/work/new?in=p1&research=1");
    expect(legacyModeRedirect("/work/abc")).toBeNull();
    expect(legacyModeRedirect("/coding/abc")).toBeNull();
    expect(legacyModeRedirect("/")).toBeNull();
  });

  it("opens a new task where 3.0 had an opening page or a mode home", () => {
    expect(homeRedirect("/")).toBe("/work/new");
    expect(homeRedirect("/work")).toBe("/work/new");
    expect(homeRedirect("/work/")).toBe("/work/new");
    expect(homeRedirect("/coding")).toBe("/coding/new");
    expect(homeRedirect("/", "?settings=providers")).toBe("/work/new?settings=providers");
    expect(homeRedirect("/coding", "?in=p1")).toBe("/coding/new?in=p1");
    expect(homeRedirect("/audit")).toBe("/work/new?settings=audit");
    expect(homeRedirect("/work/new")).toBeNull();
    expect(homeRedirect("/work/abc")).toBeNull();
    expect(homeRedirect("/coding/new")).toBeNull();
  });
});
