/**
 * Signed Windows builds with a certificate whose key never leaves its token or
 * cloud HSM (docs/CODE_SIGNING.md). Since June 2023 a code-signing key must
 * live on such hardware, so there is no .pfx to hand electron-builder: the
 * certificate is picked from the Windows certificate store by its SHA-1
 * thumbprint, and signtool asks the token (Certum SimplySign, a YubiKey, ...)
 * to sign. Nothing secret is read here or written anywhere: the thumbprint is
 * public, and the key stays on the token.
 *
 *   set FLOW_SIGN_CERT_SHA1=<40 hex characters>
 *   npm --prefix desktop run dist:win:signed
 */
import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const DEFAULT_TIMESTAMP_URL = "http://time.certum.pl";
export const DEFAULT_PUBLISHER = "Gowtham S";

/** electron-builder overrides for signing, from the environment; throws on a
 * missing or malformed thumbprint rather than building unsigned. */
export function signingArgs(env) {
  const sha1 = String(env.FLOW_SIGN_CERT_SHA1 ?? "")
    .replace(/[\s:]/g, "")
    .toUpperCase();
  if (!/^[0-9A-F]{40}$/.test(sha1)) {
    throw new Error(
      "FLOW_SIGN_CERT_SHA1 must be the certificate's SHA-1 thumbprint (40 hex characters). " +
        "See docs/CODE_SIGNING.md.",
    );
  }
  const timestamp = String(env.FLOW_SIGN_TIMESTAMP_URL || DEFAULT_TIMESTAMP_URL);
  if (!/^https?:\/\/\S+$/.test(timestamp)) {
    throw new Error("FLOW_SIGN_TIMESTAMP_URL must be an http(s) URL.");
  }
  const publisher = String(env.FLOW_SIGN_PUBLISHER || DEFAULT_PUBLISHER);
  return [
    `-c.win.signtoolOptions.certificateSha1=${sha1}`,
    `-c.win.signtoolOptions.rfc3161TimeStampServer=${timestamp}`,
    "-c.win.signtoolOptions.signingHashAlgorithms=sha256",
    `-c.win.signtoolOptions.publisherName=${publisher}`,
  ];
}

/** The executables a release must carry a valid signature on. */
export function releaseExecutables(releaseDir) {
  const top = readdirSync(releaseDir).filter((name) => name.toLowerCase().endsWith(".exe"));
  return [
    ...top.map((name) => path.join(releaseDir, name)),
    path.join(releaseDir, "win-unpacked", "Flow.exe"),
  ];
}

function verifySignatures(files, publisher) {
  for (const file of files) {
    const script =
      `$s = Get-AuthenticodeSignature -LiteralPath '${file.replace(/'/g, "''")}'; ` +
      "if ($s.Status -ne 'Valid') { Write-Output $s.Status; exit 1 }; " +
      "$s.SignerCertificate.Subject";
    const result = spawnSync("powershell.exe", ["-NoProfile", "-Command", script], {
      encoding: "utf8",
    });
    const subject = (result.stdout || "").trim();
    if (result.status !== 0) throw new Error(`${file}: signature is ${subject || "not valid"}`);
    if (!subject.includes(publisher)) throw new Error(`${file}: signed by ${subject}`);
    console.log(`[signing] ${path.basename(file)}: valid, ${subject}`);
  }
}

function main() {
  if (process.platform !== "win32") throw new Error("Signed Windows builds run on Windows.");
  const args = signingArgs(process.env);
  const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const built = spawnSync(
    "npx",
    [
      "electron-builder",
      "--win",
      "--x64",
      "--projectDir",
      ".",
      "--config",
      "electron-builder.yml",
      ...args,
    ],
    { cwd: desktop, stdio: "inherit", shell: true },
  );
  if (built.status !== 0) process.exit(built.status ?? 1);
  verifySignatures(
    releaseExecutables(path.join(desktop, "release")),
    process.env.FLOW_SIGN_PUBLISHER || DEFAULT_PUBLISHER,
  );
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  try {
    main();
  } catch (error) {
    console.error(`[signing] ${error instanceof Error ? error.message : String(error)}`);
    process.exit(1);
  }
}
