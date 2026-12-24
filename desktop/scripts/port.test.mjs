/** The backend's address stays the same, so what the window remembers does too. */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import net from "node:net";
import test from "node:test";

const require = createRequire(import.meta.url);
const { choosePort, portIsFree } = require("../electron/port.cjs");

/** One launch after another against the same saved state. */
function launches(taken = new Set()) {
  let state = {};
  let next = 21_100;
  return {
    taken,
    state: () => state,
    launch: () =>
      choosePort({
        read: () => state,
        remember: (patch) => {
          state = { ...state, ...patch };
        },
        isFree: async (port) => !taken.has(port),
        random: () => next++,
      }),
  };
}

test("the first launch picks a port and the next ones keep it", async () => {
  const app = launches();
  const first = await app.launch();
  assert.equal(await app.launch(), first);
  assert.equal(await app.launch(), first);
});

test("a port taken once is tried again; taken twice, the new one is kept", async () => {
  const app = launches();
  const first = await app.launch();
  app.taken.add(first);
  const second = await app.launch();
  assert.notEqual(second, first);
  app.taken.delete(first);
  assert.equal(await app.launch(), first, "back to the remembered address");

  app.taken.add(first);
  await app.launch();
  const kept = await app.launch();
  app.taken.delete(first);
  assert.equal(await app.launch(), kept);
});

test("a damaged saved port is replaced, and with none free the system chooses", async () => {
  for (const port of ["21000", 80, 70_000, null, 1.5]) {
    const chosen = await choosePort({
      read: () => ({ port }),
      remember: () => undefined,
      isFree: async () => true,
      random: () => 22_222,
    });
    assert.equal(chosen, 22_222);
  }
  assert.equal(
    await choosePort({ read: () => ({}), remember: () => undefined, isFree: async () => false }),
    0,
  );
});

test("a port something else is listening on does not count as free", async () => {
  const other = net.createServer();
  await new Promise((resolve) => other.listen(0, "127.0.0.1", resolve));
  const { port } = other.address();
  assert.equal(await portIsFree(port), false);
  await new Promise((resolve) => other.close(resolve));
  assert.equal(await portIsFree(port), true);
});
