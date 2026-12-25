import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { ComposerMenu } from "./ComposerMenu";

const settings = (web_search: string) =>
  ({
    settings: { research: { web_search, default_preset: "standard" } },
  }) as unknown as Bootstrap;

const plus = () => screen.getByRole("button", { name: "Add files and options" });
const panel = () => screen.getByRole("dialog", { name: "Add files and options" });

describe("the composer's ＋, opened", () => {
  beforeEach(() => {
    useSession.setState({ mode: "work", sessionId: null, timeline: [] });
    useApp.setState({ bootstrap: settings("auto") });
    render(<ComposerMenu onAttach={vi.fn()} />);
  });

  afterEach(() => useApp.setState({ bootstrap: null }));

  it("with the mouse, takes the focus itself and marks no row", () => {
    fireEvent.click(plus(), { detail: 1 });
    expect(panel()).toHaveFocus();
  });

  it("with the keyboard, starts on the first row", () => {
    fireEvent.click(plus(), { detail: 0 });
    expect(within(panel()).getByRole("button", { name: /Attach files/ })).toHaveFocus();
  });

  it("colours the icon of what is on, and leaves the rest grey", () => {
    fireEvent.click(plus());
    const icon = (name: string) =>
      within(panel()).getByRole("group", { name }).querySelector(".composer-menu-icon");
    expect(icon("Web search")).toHaveClass("accent");
    expect(icon("Research")?.className).toBe("composer-menu-icon");
  });
});
