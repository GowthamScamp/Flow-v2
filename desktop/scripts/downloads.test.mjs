/** Flow's folders and "Show in folder": what the page can and cannot ask for. */
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import fs from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { runInNewContext } from "node:vm";

const require = createRequire(import.meta.url);
const { KEPT, KEPT_FOR_MS, createDownloads } = require("../electron/downloads.cjs");
const main = readFileSync(new URL("../electron/main.cjs", import.meta.url), "utf8");
const preload = readFileSync(new URL("../electron/preload.cjs", import.meta.url), "utf8");

class FakeDownload extends EventEmitter {
  constructor(file) {
    super();
    this.getSavePath = () => file;
  }
}

function setup({ exists = () => true } = {}) {
  const announced = [];
  const shown = [];
  const clock = { now: 1_000 };
  const downloads = createDownloads({
    showInFolder: (file) => shown.push(file),
    announce: (done) => announced.push(done),
    exists,
    now: () => clock.now,
  });
  const save = (file, state = "completed") => {
    const item = new FakeDownload(file);
    downloads.follow(item);
    item.emit("done", {}, state);
    return announced.at(-1);
  };
  return { downloads, announced, shown, clock, save };
}

test("a saved file is announced by name and shown by its id", () => {
  const { downloads, announced, shown, save } = setup();
  const file = path.join("C:", "Users", "someone", "Reports", "Pilot.docx");
  const done = save(file);
  assert.deepEqual(Object.keys(done).sort(), ["filename", "id"]);
  assert.equal(done.filename, "Pilot.docx");
  assert.match(done.id, /^[0-9a-f-]{36}$/);
  assert.equal(downloads.show(done.id), true);
  assert.deepEqual(shown, [file]);
  assert.equal(announced.length, 1);
});

test("a cancelled or failed download is not offered", () => {
  const { announced, save } = setup();
  save("C:/a.md", "cancelled");
  save("C:/a.md", "interrupted");
  save("", "completed");
  assert.deepEqual(announced, []);
});

test("nothing but a known id is shown: no path, no guess, no old one", () => {
  const { downloads, shown, clock, save } = setup();
  for (const id of ["C:/Windows/System32", "", null, undefined, 5, {}, ["C:/x"]]) {
    assert.equal(downloads.show(id), false);
  }
  const first = save("C:/first.md");
  clock.now += KEPT_FOR_MS;
  assert.equal(downloads.show(first.id), false, "forgotten after a while");
  const second = save("C:/second.md");
  for (let index = 0; index < KEPT; index += 1) save(`C:/${index}.md`);
  assert.equal(downloads.show(second.id), false, "and once many have followed");
  assert.deepEqual(shown, []);
});

test("a file moved or deleted since is not shown", () => {
  const { downloads, shown, save } = setup({ exists: () => false });
  assert.equal(downloads.show(save("C:/gone.md").id), false);
  assert.deepEqual(shown, []);
});

/** The two handlers of main.cjs, with a page that may or may not be trusted. */
function handlers({ userData, trusted = true, openPath = async () => "" }) {
  const start = main.indexOf("/** The folders Settings can open");
  const end = main.indexOf("/** The legal texts", start);
  const folder = main.slice(main.indexOf("function dataFolder("));
  const handled = {};
  const opened = [];
  runInNewContext(`${folder.slice(0, folder.indexOf("\n}\n") + 2)}\n${main.slice(start, end)}`, {
    app: { getPath: () => userData },
    path,
    fs,
    ipcMain: { handle: (name, callback) => (handled[name] = callback) },
    trustedRenderer: () => trusted,
    createDownloads,
    isBackendUrl: () => true,
    win: null,
    shell: {
      openPath: async (target) => {
        opened.push(target);
        return openPath(target);
      },
      showItemInFolder: () => undefined,
    },
    log: () => undefined,
  });
  return { handled, opened };
}

test("Settings can open Flow's data folder and its skills folder, and no other", async (t) => {
  const userData = mkdtempSync(path.join(tmpdir(), "flow-folders-"));
  t.after(() => rmSync(userData, { recursive: true, force: true }));
  const { handled, opened } = handlers({ userData });
  const open = handled["flow:open-folder"];

  assert.equal(await open({}, "skills"), true);
  assert.ok(statSync(path.join(userData, "data", "skills")).isDirectory(), "made when missing");
  assert.equal(await open({}, "data"), true);
  assert.deepEqual(opened, [path.join(userData, "data", "skills"), path.join(userData, "data")]);
  for (const other of ["..", "C:/Windows", "constructor", "", undefined, null, ["data", "x"]]) {
    assert.equal(await open({}, other), false, String(other));
  }
  assert.equal(opened.length, 2);

  // A program of that name in place of the folder is never run.
  rmSync(path.join(userData, "data", "skills"), { recursive: true });
  writeFileSync(path.join(userData, "data", "skills"), "");
  assert.equal(await open({}, "skills"), false);
  assert.equal(opened.length, 2);
});

test("a folder Windows cannot open is reported", async (t) => {
  const userData = mkdtempSync(path.join(tmpdir(), "flow-folders-"));
  t.after(() => rmSync(userData, { recursive: true, force: true }));
  const { handled } = handlers({ userData, openPath: async () => "no such app" });
  assert.equal(await handled["flow:open-folder"]({}, "data"), false);
});

test("another page than the app's own gets neither", async () => {
  const { handled, opened } = handlers({ userData: "unused", trusted: false });
  await assert.rejects(handled["flow:open-folder"]({}, "data"), /untrusted/);
  assert.throws(() => handled["flow:show-download"]({}, "id"), /untrusted/);
  assert.deepEqual(opened, []);
});

test("only downloads of the app's window are followed", () => {
  assert.match(
    main,
    /function followDownload\(_event, item, contents\) \{\s*if \(win && !win\.isDestroyed\(\) && contents === win\.webContents\) downloads\.follow\(item\);/,
  );
  assert.match(main, /session\.on\("will-download", followDownload\)/);
});

test("the bridge passes on a name and an id, never a path", () => {
  assert.match(
    preload,
    /openFolder: \(which\) => ipcRenderer\.invoke\("flow:open-folder", which\)/,
  );
  assert.match(preload, /showDownload: \(id\) => ipcRenderer\.invoke\("flow:show-download", id\)/);
  assert.match(preload, /ipcRenderer\.removeListener\("flow:download-done", listener\)/);
});
