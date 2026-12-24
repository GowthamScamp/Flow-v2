/** The app draws its own title bar on Windows and Linux (ADR-056). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
const preload = readFileSync(new URL("../electron/preload.cjs", import.meta.url), "utf8");

/** Run one top-level function from main.cjs with the given globals. */
function shellFunction(name, globals = {}) {
  const start = source.indexOf(`function ${name}(`);
  assert.ok(start >= 0, `${name} exists`);
  const end = source.indexOf("\n}\n", start);
  return runInNewContext(`${source.slice(start, end + 2)}\n${name}`, globals);
}

const HEX_COLOUR = /^#[0-9a-f]{6}$/i;

test("the window hides the system bar and keeps the system's own buttons", () => {
  assert.match(
    source,
    /const CUSTOM_TITLE_BAR = process\.platform === "win32" \|\| process\.platform === "linux";/,
  );
  assert.match(
    source,
    /\.\.\.\(CUSTOM_TITLE_BAR\s*\?\s*\{\s*titleBarStyle: "hidden",\s*titleBarOverlay: \{ \.\.\.rememberedTitleBar\(\), height: TITLE_BAR_HEIGHT \},/,
  );
  // Not frameless: the system keeps snap layouts and resize edges.
  assert.doesNotMatch(source, /frame:\s*false/);
});

test("the renderer and the shell agree on the strip's height", () => {
  assert.match(source, /const TITLE_BAR_HEIGHT = 36;/);
  assert.match(
    preload,
    /titleBarHeight: process\.platform === "win32" \|\| process\.platform === "linux" \? 36 : 0,/,
  );
});

test("only two #rrggbb colours are accepted for the buttons", () => {
  const valid = shellFunction("validTitleBar", { HEX_COLOUR });
  assert.equal(valid({ color: "#17181b", symbolColor: "#b0b2b8" }), true);
  for (const value of [
    null,
    "#17181b",
    { color: "#17181b" },
    { color: "red", symbolColor: "#b0b2b8" },
    { color: "#17181b", symbolColor: "rgb(1,2,3)" },
    { color: "#17181b; x", symbolColor: "#b0b2b8" },
  ]) {
    assert.equal(valid(value), false, JSON.stringify(value));
  }
});

test("a reported colour reaches the buttons only from the app's own page", () => {
  const handler = source.slice(source.indexOf('ipcMain.on("flow:title-bar"'));
  assert.match(
    handler,
    /if \(!trustedRenderer\(event\) \|\| !CUSTOM_TITLE_BAR \|\| !validTitleBar\(value\)\) return;/,
  );
  assert.match(handler, /win\.setTitleBarOverlay\(\{ \.\.\.colours, height: TITLE_BAR_HEIGHT \}\)/);
});

test("the remembered colours are used only when they are valid", () => {
  const DEFAULT_TITLE_BAR = { color: "#17181b", symbolColor: "#b0b2b8" };
  const validTitleBar = shellFunction("validTitleBar", { HEX_COLOUR });
  // Through JSON: objects made inside the VM have another realm's prototype.
  const remembered = (saved) =>
    JSON.parse(
      JSON.stringify(
        shellFunction("rememberedTitleBar", {
          readWindowState: () => saved,
          validTitleBar,
          DEFAULT_TITLE_BAR,
        })(),
      ),
    );
  assert.deepEqual(remembered({ titleBar: { color: "#fbfbfa", symbolColor: "#606168" } }), {
    color: "#fbfbfa",
    symbolColor: "#606168",
  });
  assert.deepEqual(remembered({}), DEFAULT_TITLE_BAR);
  assert.deepEqual(
    remembered({ titleBar: { color: "x", symbolColor: "#606168" } }),
    DEFAULT_TITLE_BAR,
  );
});

test("the splash is readable on a light ground and on a dark one (B-185)", () => {
  const readableOn = shellFunction("readableOn");
  assert.equal(readableOn("#f4f4f2").text, "#202124");
  assert.equal(readableOn("#111214").text, "#e8e8ea");
  for (const ground of ["#f4f4f2", "#111214", "#fbfbfa", "#17181b"]) {
    assert.match(readableOn(ground).track, HEX_COLOUR);
  }
});

test("the splash can move the window while the app loads", () => {
  const page = shellFunction("loadingPage", {
    rememberedGround: () => "#f4f4f2",
    readableOn: shellFunction("readableOn"),
    CUSTOM_TITLE_BAR: true,
    TITLE_BAR_HEIGHT: 36,
  })("Starting…");
  const html = decodeURIComponent(page.slice(page.indexOf(",") + 1));
  assert.match(
    html,
    /\.drag\{position:fixed;top:0;left:0;right:0;height:36px;-webkit-app-region:drag\}/,
  );
  assert.match(html, /<div class="drag"><\/div>/);
  assert.match(html, /color:#202124/);
});

test("the splash draws the same mark as the app", () => {
  const logo = readFileSync(
    new URL("../../frontend/src/components/brand/FlowLogo.tsx", import.meta.url),
    "utf8",
  );
  const page = shellFunction("loadingPage", {
    rememberedGround: () => "#f4f4f2",
    readableOn: shellFunction("readableOn"),
    CUSTOM_TITLE_BAR: true,
    TITLE_BAR_HEIGHT: 36,
  })("Starting…");
  const html = decodeURIComponent(page.slice(page.indexOf(",") + 1));
  const centres = [...logo.matchAll(/d=\{wave\(([\d.]+)\)\}/g)].map((match) => match[1]);
  assert.equal(centres.length, 3);
  for (const y of centres) assert.ok(html.includes(`<path d="M7.5 ${y}C`), `a wave at ${y}`);
});
