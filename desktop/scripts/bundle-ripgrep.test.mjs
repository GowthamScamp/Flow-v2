import assert from "node:assert/strict";
import test from "node:test";
import { ASSETS, VERSION, sha256, verifyArchive } from "./bundle-ripgrep.mjs";

test("every pinned asset names this version and a full SHA-256", () => {
  for (const asset of Object.values(ASSETS)) {
    assert.ok(asset.archive.includes(VERSION), asset.archive);
    assert.match(asset.sha256, /^[0-9a-f]{64}$/);
  }
});

test("an archive is accepted only with the reviewed checksum", () => {
  const bytes = Buffer.from("not really ripgrep");
  assert.doesNotThrow(() => verifyArchive(bytes, sha256(bytes)));
  assert.throws(() => verifyArchive(bytes, "0".repeat(64)), /checksum mismatch/);
});
