import assert from "node:assert/strict";
import test from "node:test";
import {
  ASSET,
  LICENSES,
  SIGNER,
  TAG,
  VERSION,
  checkSigned,
  sha256,
  verifyBytes,
} from "./bundle-cua-driver.mjs";

test("the pinned release names this version and full SHA-256s", () => {
  assert.ok(ASSET.archive.includes(VERSION), ASSET.archive);
  assert.ok(TAG.endsWith(VERSION), TAG);
  for (const pinned of [ASSET, ...LICENSES]) assert.match(pinned.sha256, /^[0-9a-f]{64}$/);
});

test("only the driver and its UIAccess worker are bundled, never an installer", () => {
  assert.deepEqual(ASSET.executables, ["cua-driver.exe", "cua-driver-uia.exe"]);
});

test("a file is accepted only with the reviewed checksum and within the bound", () => {
  const bytes = Buffer.from("not really cua-driver");
  assert.doesNotThrow(() => verifyBytes(bytes, sha256(bytes)));
  assert.throws(() => verifyBytes(bytes, "0".repeat(64)), /checksum mismatch/);
  assert.throws(() => verifyBytes(bytes, sha256(bytes), 4), /over the reviewed bound/);
});

test("an executable must carry a valid signature from Cua AI, Inc.", () => {
  const signed = () => ({
    status: "Valid",
    subject: `CN="${SIGNER}", O="${SIGNER}", L=San Francisco, S=California, C=US`,
  });
  assert.doesNotThrow(() => checkSigned("C:\\x\\cua-driver.exe", signed));
  assert.throws(
    () => checkSigned("C:\\x\\cua-driver.exe", () => ({ status: "NotSigned", subject: "" })),
    /signature is NotSigned/,
  );
  assert.throws(
    () =>
      checkSigned("C:\\x\\cua-driver.exe", () => ({
        status: "Valid",
        subject: 'CN="Someone Else", O="Someone Else", C=US',
      })),
    /not Cua AI, Inc\./,
  );
});
