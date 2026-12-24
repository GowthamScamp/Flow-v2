import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const {
  DEFAULT_STOP_KEY,
  createActivityController,
  createEventParser,
  keyLabel,
  parseActivity,
  stopKeyFrom,
  watchActivity,
} = require("../electron/activity.cjs");

/** What was asked of the shell; the default key goes unnamed. */
function recorder() {
  const calls = [];
  const taken = new Set();
  const named = (what, key) => (key === DEFAULT_STOP_KEY ? what : `${what} ${key}`);
  return {
    calls,
    taken,
    refuseKey: (key = DEFAULT_STOP_KEY) => taken.add(key),
    actions: {
      registerStopKey: (key) => {
        calls.push(named("register", key));
        return !taken.has(key);
      },
      unregisterStopKey: (key) => calls.push(named("unregister", key)),
      stopKeyRefused: (key) => calls.push(named("refused", key)),
      showIndicator: (app, key) =>
        calls.push(key === "Ctrl+Alt+Shift+S" ? `show ${app}` : `show ${app} [${key}]`),
      hideIndicator: () => calls.push("hide"),
    },
  };
}

test("the stop key is held only while something runs", () => {
  const { calls, actions } = recorder();
  const activity = createActivityController(actions);

  activity.update({ busy: false, usingApp: null });
  activity.update({ busy: true, usingApp: null });
  activity.update({ busy: true, usingApp: null });
  activity.update({ busy: false, usingApp: null });

  assert.deepEqual(calls, ["register", "unregister"]);
  assert.equal(activity.armed, false);
});

test("the indicator shows while an app is in use, and follows the app", () => {
  const { calls, actions } = recorder();
  const activity = createActivityController(actions);

  activity.update({ busy: true, usingApp: "Notepad" });
  activity.update({ busy: true, usingApp: "Notepad" });
  activity.update({ busy: true, usingApp: "Calculator" });
  activity.update({ busy: true, usingApp: null });

  assert.deepEqual(calls, ["register", "show Notepad", "show Calculator", "hide"]);
});

test("losing the backend lets go of the key and the indicator", () => {
  const { calls, actions } = recorder();
  const activity = createActivityController(actions);

  activity.update({ busy: true, usingApp: "Notepad" });
  activity.reset();
  activity.reset();

  assert.deepEqual(calls, ["register", "show Notepad", "unregister", "hide"]);
  assert.equal(activity.shown, null);
});

test("busy follows the stream, whether or not the stop key could be had", () => {
  const { actions, refuseKey } = recorder();
  refuseKey();
  const activity = createActivityController(actions);

  assert.equal(activity.busy, false);
  activity.update({ busy: true, usingApp: null });
  assert.equal(activity.busy, true);
  assert.equal(activity.armed, false);
  activity.reset();
  assert.equal(activity.busy, false);
});

test("a key another app holds is said once, and tried again", () => {
  const { calls, actions, refuseKey, taken } = recorder();
  const logged = [];
  refuseKey();
  const activity = createActivityController({ ...actions, log: (...parts) => logged.push(parts) });

  // The bar never names a key that would not work.
  activity.update({ busy: true, usingApp: "Notepad" });
  activity.update({ busy: true, usingApp: "Notepad" });
  assert.deepEqual(calls, ["register", "refused", "show Notepad []", "register"]);
  assert.equal(logged.length, 1);

  // Free again: the bar says so too.
  calls.length = 0;
  taken.clear();
  activity.update({ busy: true, usingApp: "Notepad" });
  assert.deepEqual(calls, ["register", "show Notepad"]);
});

test("the stop key chosen in Settings is the one that works, also in a run under way", () => {
  const { calls, actions } = recorder();
  const activity = createActivityController(actions);
  activity.update({ busy: true, usingApp: "Notepad" });
  calls.length = 0;

  assert.equal(activity.setStopKey("Control+Super+K"), true);
  assert.deepEqual(calls, ["unregister", "register Control+Super+K", "show Notepad [Ctrl+Win+K]"]);

  // Saving any other setting hands over the same key: nothing to do.
  calls.length = 0;
  assert.equal(activity.setStopKey("Control+Super+K"), true);
  assert.deepEqual(calls, []);

  activity.update({ busy: false, usingApp: null });
  assert.deepEqual(calls, ["unregister Control+Super+K", "hide"]);
});

test("a key chosen while idle is tried at once and let go again", () => {
  const { calls, actions, refuseKey } = recorder();
  const activity = createActivityController(actions);

  assert.equal(activity.setStopKey("Control+Alt+K"), true);
  assert.deepEqual(calls, ["register Control+Alt+K", "unregister Control+Alt+K"]);
  assert.equal(activity.armed, false);

  calls.length = 0;
  refuseKey("Control+Alt+J");
  assert.equal(activity.setStopKey("Control+Alt+J"), false);
  assert.deepEqual(calls, ["register Control+Alt+J", "refused Control+Alt+J"]);
});

test("the controller starts with the key it is given", () => {
  const { calls, actions } = recorder();
  const activity = createActivityController(actions, "Control+Alt+K");
  activity.update({ busy: true, usingApp: null });
  assert.deepEqual(calls, ["register Control+Alt+K"]);
});

test("only a key Settings would accept is used", () => {
  for (const key of ["Control+Alt+K", "Ctrl+Shift+9", "Control+Alt+Super+S"]) {
    assert.equal(stopKeyFrom(key), key);
  }
  for (const key of [undefined, null, 5, "", "K", "Control+K", "Control+Alt+F4", "Alt+Alt+k"]) {
    assert.equal(stopKeyFrom(key), DEFAULT_STOP_KEY, String(key));
  }
});

test("an event stream is split into its data, whatever the chunks", () => {
  const seen = [];
  const parse = createEventParser((data) => seen.push(data));

  parse(': hello\n\ndata: {"a"');
  parse(":1}\r\n\r\ndata: one\ndata: two\n");
  parse("\n");

  assert.deepEqual(seen, ['{"a":1}', "one\ntwo"]);
});

test("only a well-formed snapshot is used", () => {
  assert.deepEqual(parseActivity('{"busy":true,"runs":1,"using_app":"Notepad"}'), {
    busy: true,
    runs: 1,
    usingApp: "Notepad",
  });
  assert.deepEqual(parseActivity('{"busy":false,"runs":0,"using_app":null}'), {
    busy: false,
    runs: 0,
    usingApp: null,
  });
  assert.equal(parseActivity("not json"), null);
  assert.equal(parseActivity('{"busy":"yes","runs":1}'), null);
  assert.equal(parseActivity('{"busy":true,"runs":1,"using_app":5}'), null);
});

test("the stop key reads as people write it", () => {
  assert.equal(DEFAULT_STOP_KEY, "Control+Alt+Shift+S");
  assert.equal(keyLabel(DEFAULT_STOP_KEY), "Ctrl+Alt+Shift+S");
  assert.equal(keyLabel("CommandOrControl+Super+K"), "Ctrl+Win+K");
});

function streamOf(...chunks) {
  const encoder = new TextEncoder();
  return {
    ok: true,
    status: 200,
    body: (async function* body() {
      for (const chunk of chunks) yield encoder.encode(chunk);
    })(),
  };
}

test("the watcher reads snapshots, and reconnects when the stream drops", async () => {
  const controller = new AbortController();
  const snapshots = [];
  const events = [];
  const requests = [];
  const responses = [
    streamOf('data: {"busy":true,"runs":1,"using_app":null}\n\n'),
    { ok: false, status: 503, body: null },
    streamOf('data: {"busy":false,"runs":0,"using_app":null}\n\n'),
  ];

  await watchActivity({
    origin: "http://127.0.0.1:1",
    token: "t0ken",
    signal: controller.signal,
    fetchImpl: async (url, init) => {
      requests.push({ url, auth: init.headers.authorization });
      const next = responses.shift();
      if (!next) {
        controller.abort();
        throw new Error("aborted");
      }
      return next;
    },
    wait: async (ms) => {
      events.push(`wait ${ms}`);
    },
    onSnapshot: (snapshot) => snapshots.push(snapshot.busy),
    onDisconnect: () => events.push("disconnect"),
  });

  assert.deepEqual(snapshots, [true, false]);
  assert.equal(requests[0].url, "http://127.0.0.1:1/api/v1/runtime/activity");
  assert.equal(requests[0].auth, "Bearer t0ken");
  // A good stream resets the delay; a failed attempt lengthens it.
  assert.deepEqual(events, [
    "disconnect",
    "wait 500",
    "disconnect",
    "wait 1000",
    "disconnect",
    "wait 500",
  ]);
});
