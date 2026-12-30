/** The npm locks must install a correct tree on every system, not only on the one that wrote them. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const LIBC = { gnu: "glibc", musl: "musl" };

test("a Linux package for one C library says which one", () => {
  // npm can leave this out when it writes a lock on Windows. Linux then installs
  // both packages, and `npm ls` calls one of them invalid (AUDIT B-339).
  let checked = 0;
  for (const name of ["frontend", "desktop", "e2e"]) {
    const lock = new URL(`../../${name}/package-lock.json`, import.meta.url);
    for (const [place, entry] of Object.entries(JSON.parse(readFileSync(lock, "utf8")).packages)) {
      const kind = /-(gnu|musl)$/.exec(place)?.[1];
      if (!kind || !entry.os?.includes("linux")) continue;
      assert.deepEqual(entry.libc, [LIBC[kind]], `${name}: ${place}`);
      checked += 1;
    }
  }
  assert.ok(checked > 0, "no such package was found: check the pattern");
});
