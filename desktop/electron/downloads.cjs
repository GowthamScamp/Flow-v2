"use strict";

/**
 * "Show in folder" for a file the user just saved.
 *
 * Where a download went is known only here: the main process keeps the path
 * and gives the page a random id and the file's name. The page can ask to be
 * shown that file, and can name no other: it never sees or sends a path.
 */

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

/** How many finished downloads can still be shown, newest first to stay. */
const KEPT = 20;
/** How long one can be shown; the offer on screen is long gone by then. */
const KEPT_FOR_MS = 60 * 60 * 1000;

/**
 * @param {{
 *   showInFolder: (file: string) => void,
 *   announce: (done: { id: string, filename: string }) => void,
 *   exists?: (file: string) => boolean,
 *   now?: () => number,
 *   log?: (...parts: unknown[]) => void,
 * }} options
 */
function createDownloads({
  showInFolder,
  announce,
  exists = fs.existsSync,
  now = Date.now,
  log = () => undefined,
}) {
  /** @type {Map<string, { file: string, at: number }>} */
  const finished = new Map();

  function forgetOld() {
    for (const [id, { at }] of finished) {
      if (finished.size > KEPT || now() - at >= KEPT_FOR_MS) finished.delete(id);
    }
  }

  return {
    /**
     * Follow one download to its end; one cancelled or failed is not offered.
     *
     * @param {import("electron").DownloadItem} item
     */
    follow(item) {
      item.once("done", (_event, state) => {
        if (state !== "completed") {
          log("a download did not finish:", state);
          return;
        }
        const file = item.getSavePath();
        if (!file) return;
        const id = crypto.randomUUID();
        finished.set(id, { file, at: now() });
        forgetOld();
        announce({ id, filename: path.basename(file) });
      });
    },
    /**
     * Show a finished download in the file manager.
     *
     * @param {unknown} id
     * @returns {boolean} false for an id that is not known, or a file since moved
     */
    show(id) {
      forgetOld();
      const known = typeof id === "string" ? finished.get(id) : undefined;
      if (!known || !exists(known.file)) return false;
      showInFolder(known.file);
      return true;
    },
  };
}

module.exports = { KEPT, KEPT_FOR_MS, createDownloads };
