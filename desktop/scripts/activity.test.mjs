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
  watchActivity,
} = require("../electron/activity.cjs");

function recorder() {
  const calls = [];
  let accept = true;
  return {
    calls,
    refuseKey() {
      accept = false;
    },
    actions: {
      registerStopKey: () => {
        calls.push("register");
        return accept;
      },
      unregisterStopKey: () => calls.push("unregister"),
      showIndicator: (app) => calls.push(`show ${app}`),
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

test("a key another app holds is tried again on the next run", () => {
  const { calls, actions, refuseKey } = recorder();
  const logged = [];
  refuseKey();
  const activity = createActivityController({ ...actions, log: (...parts) => logged.push(parts) });

  activity.update({ busy: true, usingApp: null });
  activity.update({ busy: true, usingApp: null });

  assert.deepEqual(calls, ["register", "register"]);
  assert.equal(logged.length, 2);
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
