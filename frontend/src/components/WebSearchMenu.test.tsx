import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { backend } from "../api/client";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { WebSearchMenu } from "./WebSearchMenu";

function withSetting(web_search: "off" | "ask" | "auto" | undefined) {
  const settings = {
    research: { web_search, selected_search_profile_id: null },
  } as unknown as Bootstrap["settings"];
  useApp.setState({
    bootstrap: { settings } as Bootstrap,
    refresh: vi.fn().mockResolvedValue(undefined),
  });
  return settings;
}

beforeEach(() => {
  useSession.setState({ mode: "work" });
});

afterEach(() => {
  useApp.setState({ bootstrap: null });
});

test("shows the current choice, Ask each time when none is stored", () => {
  withSetting(undefined);
  render(<WebSearchMenu />);
  expect(screen.getByRole("button", { name: "Web search: Ask" })).toBeVisible();
});

test("offers Off, Ask and Auto, each saying what it does", () => {
  withSetting("auto");
  render(<WebSearchMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Web search: Auto" }));
  const items = screen.getAllByRole("menuitemradio");
  expect(items.map((item) => item.textContent)).toEqual([
    "OffAnswers without searching the web.",
    "AskAsks before each search or page it reads.",
    "AutoSearches the web when it helps, without asking.",
  ]);
  expect(items[2]).toHaveAttribute("aria-checked", "true");
});

test("in Research, Ask is one approval per round of searches", () => {
  useSession.setState({ mode: "research" });
  withSetting("ask");
  render(<WebSearchMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Web search: Ask" }));
  expect(screen.getByText("Shows each round of searches and asks first.")).toBeVisible();
  expect(screen.getByText("Uses only your files and documents.")).toBeVisible();
});

test("a choice is saved for every mode and shows at once", async () => {
  const settings = withSetting("ask");
  vi.spyOn(backend, "settings").mockResolvedValue(settings);
  const save = vi.spyOn(backend, "saveSettings").mockImplementation(async (next) => next);
  render(<WebSearchMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Web search: Ask" }));
  fireEvent.click(screen.getByRole("menuitemradio", { name: /Off/ }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ research: expect.objectContaining({ web_search: "off" }) }),
    ),
  );
  expect(await screen.findByRole("button", { name: "Web search: Off" })).toBeVisible();
});

test("the same choice again saves nothing", () => {
  withSetting("auto");
  const save = vi.spyOn(backend, "saveSettings");
  render(<WebSearchMenu />);
  fireEvent.click(screen.getByRole("button", { name: "Web search: Auto" }));
  fireEvent.click(screen.getByRole("menuitemradio", { name: /Auto/ }));
  expect(save).not.toHaveBeenCalled();
});
