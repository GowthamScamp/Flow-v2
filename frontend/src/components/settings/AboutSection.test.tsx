import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { APP_VERSION, COPYRIGHT, LICENSE_TEXT } from "../../lib/legal";
import { SETTINGS_SECTIONS } from "../settingsSections";
import { AboutSection } from "./AboutSection";

afterEach(() => {
  delete window.flowDesktop;
});

test("the bundled license is the repository's LICENSE.txt, word for word", () => {
  const source = readFileSync(join(process.cwd(), "..", "LICENSE.txt"), "utf8");
  const normalise = (text: string) => text.replace(/\r\n/g, "\n");
  expect(normalise(LICENSE_TEXT)).toBe(normalise(source));
  expect(LICENSE_TEXT).toMatch(/^MIT License\n\nCopyright \(c\) 2026 Gowtham S\n/);
});

test("the version shown is the app's own", () => {
  const pkg = JSON.parse(readFileSync(join(process.cwd(), "package.json"), "utf8")) as {
    version: string;
  };
  expect(APP_VERSION).toBe(pkg.version);
});

test("Settings lists About & license last", () => {
  expect(SETTINGS_SECTIONS.at(-1)).toMatchObject({ id: "about", label: "About & license" });
});

test("shows the version, the copyright, what the license allows and its whole text", () => {
  render(<AboutSection />);
  expect(screen.getByText(`Version ${APP_VERSION}`)).toBeVisible();
  expect(screen.getByText(COPYRIGHT)).toBeVisible();
  expect(screen.getByText(/open source under the MIT License: anyone may use/)).toBeVisible();
  const license = screen.getByRole("region", { name: "License text" });
  expect(license).toHaveTextContent("Permission is hereby granted, free of charge");
  expect(license).toHaveTextContent("OR OTHER DEALINGS IN THE SOFTWARE.");
  // A long text the keyboard can scroll.
  expect(license).toHaveAttribute("tabindex", "0");
});

test("in the desktop app, the notices and the license open as files", async () => {
  const openLegal = vi.fn().mockResolvedValue(true);
  window.flowDesktop = { openLegal } as unknown as FlowDesktopBridge;
  render(<AboutSection />);
  fireEvent.click(screen.getByRole("button", { name: "Open third-party notices" }));
  fireEvent.click(screen.getByRole("button", { name: "Open the license as a file" }));
  expect(openLegal).toHaveBeenNthCalledWith(1, "notices");
  expect(openLegal).toHaveBeenNthCalledWith(2, "license");
});

test("in a browser, it says where the notices are instead of offering a button", () => {
  render(<AboutSection />);
  expect(screen.queryByRole("button", { name: "Open third-party notices" })).toBeNull();
  expect(screen.getByText(/THIRD_PARTY_NOTICES\.txt/)).toBeVisible();
});

test("a file that cannot be opened says so", async () => {
  window.flowDesktop = {
    openLegal: vi.fn().mockResolvedValue(false),
  } as unknown as FlowDesktopBridge;
  render(<AboutSection />);
  fireEvent.click(screen.getByRole("button", { name: "Open third-party notices" }));
  expect(await screen.findByRole("status")).toHaveTextContent(
    "The third-party notices could not be opened.",
  );
});
