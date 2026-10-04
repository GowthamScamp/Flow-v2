import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("./require-node.mjs", import.meta.url), "utf8");

function rejected(version) {
  let status = 0;
  runInNewContext(source, {
    process: {
      versions: { node: version },
      exit: (code) => {
        status = code;
      },
    },
    console: { log() {}, error() {} },
  });
  return status !== 0;
}

test("rejects Node versions unsupported by the pinned quality toolchain", () => {
  assert.equal(rejected("22.12.0"), true);
  assert.equal(rejected("23.0.0"), true);
  assert.equal(rejected("20.19.0"), true);
});

test("accepts supported Node 22 and the verified Node 24 runtime", () => {
  assert.equal(rejected("22.13.0"), false);
  assert.equal(rejected("24.18.1"), false);
});
