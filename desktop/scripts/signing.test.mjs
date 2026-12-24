/** Signed Windows builds from a certificate on a token or cloud HSM. */
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { DEFAULT_TIMESTAMP_URL, releaseExecutables, signingArgs } from "./signing.mjs";

const SHA1 = "0123456789abcdef0123456789abcdef01234567";

test("signs by thumbprint, with a timestamp and SHA-256", () => {
  const args = signingArgs({ FLOW_SIGN_CERT_SHA1: SHA1 });
  assert.deepEqual(args, [
    `-c.win.signtoolOptions.certificateSha1=${SHA1.toUpperCase()}`,
    `-c.win.signtoolOptions.rfc3161TimeStampServer=${DEFAULT_TIMESTAMP_URL}`,
    "-c.win.signtoolOptions.signingHashAlgorithms=sha256",
    "-c.win.signtoolOptions.publisherName=Gowtham S",
  ]);
});

test("a thumbprint copied from Windows with spaces still works", () => {
  const spaced = SHA1.match(/.{2}/g).join(" ");
  assert.match(signingArgs({ FLOW_SIGN_CERT_SHA1: spaced })[0], /=0123456789ABCDEF/);
});

test("never builds unsigned by mistake", () => {
  assert.throws(() => signingArgs({}), /FLOW_SIGN_CERT_SHA1/);
  assert.throws(() => signingArgs({ FLOW_SIGN_CERT_SHA1: "not-a-thumbprint" }), /40 hex/);
  assert.throws(
    () => signingArgs({ FLOW_SIGN_CERT_SHA1: SHA1, FLOW_SIGN_TIMESTAMP_URL: "ftp://x" }),
    /http/,
  );
});

test("the installer, the portable build and the app itself are checked", (t) => {
  const release = mkdtempSync(path.join(tmpdir(), "flow-release-"));
  t.after(() => rmSync(release, { recursive: true, force: true }));
  writeFileSync(path.join(release, "Flow Setup 2.1.3.exe"), "");
  writeFileSync(path.join(release, "Flow-2.1.3-portable.exe"), "");
  writeFileSync(path.join(release, "latest.yml"), "");
  mkdirSync(path.join(release, "win-unpacked"));
  const files = releaseExecutables(release).map((file) => path.relative(release, file));
  assert.deepEqual(files.sort(), [
    "Flow Setup 2.1.3.exe",
    "Flow-2.1.3-portable.exe",
    path.join("win-unpacked", "Flow.exe"),
  ]);
});

test("the signed build is one command", () => {
  const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  assert.match(pkg.scripts["dist:win:signed"], /node scripts\/signing\.mjs/);
  assert.match(pkg.scripts["dist:win:signed"], /verify:fuses:win/);
});
