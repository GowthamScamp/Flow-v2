"use strict";

/**
 * Keeps the desktop in step with what the backend is doing.
 *
 * The backend streams its activity (`GET /api/v1/runtime/activity`, an event
 * stream of `{ busy, runs, using_app }`). From it:
 *
 *  - the global stop key is registered only while something runs, so Flow
 *    holds no system-wide shortcut while idle;
 *  - the "Flow is using <app>" indicator is shown exactly while computer use
 *    drives an app. The backend refuses computer actions until the indicator
 *    reports itself visible, so a crashed or hidden indicator stops computer
 *    use instead of hiding it.
 *
 * Everything that decides is plain code here, tested without Electron
 * (desktop/scripts/activity.test.mjs); main.cjs supplies the Electron calls.
 */

/** The stop key Flow ships with, in Electron's accelerator syntax. */
const DEFAULT_STOP_KEY = "Control+Alt+Shift+S";
/** What Settings accepts (backend settings/models.py `DesktopSettings.stop_key`). */
const STOP_KEY_PATTERN = /^(?:(?:Control|Ctrl|Alt|Shift|Super|CommandOrControl)\+){2,3}[A-Z0-9]$/;

/** How long to wait before reconnecting, doubling up to the last. */
const RECONNECT_DELAYS_MS = [500, 1_000, 2_000, 5_000, 15_000];

const KEY_NAMES = { Control: "Ctrl", CommandOrControl: "Ctrl", Super: "Win" };

/**
 * An accelerator as people read it: "Control+Super+S" -> "Ctrl+Win+S".
 *
 * @param {string} accelerator
 */
function keyLabel(accelerator) {
  return accelerator
    .split("+")
    .map((part) => KEY_NAMES[part] ?? part)
    .join("+");
}

/**
 * The stop key chosen in Settings, or the default for anything that is not one:
 * a damaged setting must not leave the user without a way to stop.
 *
 * @param {unknown} value
 * @returns {string}
 */
function stopKeyFrom(value) {
  return typeof value === "string" && STOP_KEY_PATTERN.test(value) ? value : DEFAULT_STOP_KEY;
}

/**
 * Splits an event stream into its `data` payloads, whatever the chunking.
 *
 * @param {(data: string) => void} onData
 * @returns {(chunk: string) => void}
 */
function createEventParser(onData) {
  let buffer = "";
  return (chunk) => {
    buffer += chunk.replace(/\r\n/g, "\n");
    let end = buffer.indexOf("\n\n");
    while (end >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).replace(/^ /, ""))
        .join("\n");
      if (data) onData(data);
      end = buffer.indexOf("\n\n");
    }
  };
}

/**
 * One activity snapshot, or null when the payload is not one.
 *
 * @param {string} text
 * @returns {{ busy: boolean, runs: number, usingApp: string | null } | null}
 */
function parseActivity(text) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (!value || typeof value !== "object") return null;
  if (typeof value.busy !== "boolean" || !Number.isInteger(value.runs)) return null;
  const app = value.using_app;
  if (app !== null && app !== undefined && typeof app !== "string") return null;
  return { busy: value.busy, runs: value.runs, usingApp: app ? app : null };
}

/**
 * What the desktop does for each snapshot.
 *
 * @param {{
 *   registerStopKey: (key: string) => boolean,
 *   unregisterStopKey: (key: string) => void,
 *   stopKeyRefused: (key: string) => void,
 *   showIndicator: (app: string, key: string) => void,
 *   hideIndicator: () => void,
 *   log?: (...parts: unknown[]) => void,
 * }} actions `stopKeyRefused` tells the user, once for each key
 * @param {string} [firstKey] the stop key to start with
 */
function createActivityController(actions, firstKey = DEFAULT_STOP_KEY) {
  const log = actions.log || (() => undefined);
  let stopKey = firstKey;
  let armed = false;
  /** The system would not give Flow this key, and the user knows. */
  let refused = false;
  let busy = false;
  /** @type {string | null} */
  let shown = null;

  function arm() {
    armed = actions.registerStopKey(stopKey);
    if (armed) refused = false;
    else if (!refused) {
      refused = true;
      log("stop key could not be registered; another app may hold it");
      actions.stopKeyRefused(stopKey);
    }
  }

  function disarm() {
    if (!armed) return;
    actions.unregisterStopKey(stopKey);
    armed = false;
  }

  /** The bar names the key only while pressing it would work. */
  function show(app) {
    actions.showIndicator(app, armed ? keyLabel(stopKey) : "");
    shown = app;
  }

  function release() {
    busy = false;
    disarm();
    if (shown !== null) {
      actions.hideIndicator();
      shown = null;
    }
  }

  return {
    /** @param {{ busy: boolean, usingApp: string | null }} snapshot */
    update(snapshot) {
      const wasArmed = armed;
      busy = snapshot.busy;
      if (!busy) disarm();
      else if (!armed) arm();
      if (snapshot.usingApp) {
        if (snapshot.usingApp !== shown || armed !== wasArmed) show(snapshot.usingApp);
      } else if (shown !== null) {
        actions.hideIndicator();
        shown = null;
      }
    },
    /**
     * Use the key chosen in Settings, from now on and in a run under way. While
     * idle it is only tried, so a key another app holds is news now and not in
     * the middle of the next run.
     *
     * @param {string} key a valid one, see stopKeyFrom
     * @returns {boolean} whether the system lets Flow have it
     */
    setStopKey(key) {
      if (key !== stopKey) {
        disarm();
        stopKey = key;
        refused = false;
      } else if (!refused) return true;
      arm();
      if (!busy) disarm();
      if (shown !== null) show(shown);
      return !refused;
    },
    /** The backend went away: let go of the key and the indicator. */
    reset: release,
    /** Whether something is running, as far as the stream has said. */
    get busy() {
      return busy;
    },
    get armed() {
      return armed;
    },
    get shown() {
      return shown;
    },
  };
}

/**
 * Reads the activity stream until `signal` aborts, reconnecting after a drop.
 *
 * @param {{
 *   origin: string,
 *   token: string,
 *   onSnapshot: (snapshot: { busy: boolean, runs: number, usingApp: string | null }) => void,
 *   onDisconnect?: () => void,
 *   signal: AbortSignal,
 *   fetchImpl?: typeof fetch,
 *   wait?: (ms: number, signal: AbortSignal) => Promise<void>,
 *   log?: (...parts: unknown[]) => void,
 * }} options
 */
async function watchActivity({
  origin,
  token,
  onSnapshot,
  onDisconnect = () => undefined,
  signal,
  fetchImpl = fetch,
  wait = abortableWait,
  log = () => undefined,
}) {
  let attempt = 0;
  while (!signal.aborted) {
    try {
      const response = await fetchImpl(`${origin}/api/v1/runtime/activity`, {
        headers: { authorization: `Bearer ${token}`, accept: "text/event-stream" },
        signal,
      });
      if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
      attempt = 0;
      const decoder = new TextDecoder();
      const parse = createEventParser((data) => {
        const snapshot = parseActivity(data);
        if (snapshot) onSnapshot(snapshot);
      });
      for await (const chunk of response.body) {
        parse(decoder.decode(chunk, { stream: true }));
      }
    } catch (err) {
      if (signal.aborted) break;
      log("activity stream unavailable:", err instanceof Error ? err.message : String(err));
    }
    // Whatever ran is unknown until the stream is back: fail towards idle.
    onDisconnect();
    if (signal.aborted) break;
    const delay = RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)];
    attempt += 1;
    await wait(delay, signal);
  }
}

/**
 * @param {number} ms
 * @param {AbortSignal} signal
 * @returns {Promise<void>}
 */
function abortableWait(ms, signal) {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

module.exports = {
  DEFAULT_STOP_KEY,
  RECONNECT_DELAYS_MS,
  createActivityController,
  createEventParser,
  keyLabel,
  parseActivity,
  stopKeyFrom,
  watchActivity,
};
