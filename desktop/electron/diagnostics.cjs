/** Fixed-endpoint diagnostics download; the renderer supplies no URL, path or bytes. */
const fs = require("node:fs/promises");
const crypto = require("node:crypto");

const MAX_BYTES = 22 * 1024 * 1024;

async function downloadDiagnostics(origin, token, fetchBundle = fetch) {
  const base = new URL(origin);
  if (
    base.protocol !== "http:" ||
    !["127.0.0.1", "[::1]"].includes(base.hostname) ||
    !base.port ||
    base.username ||
    base.password ||
    base.search ||
    base.hash ||
    base.pathname !== "/" ||
    !token
  )
    throw new Error("Diagnostics backend is unavailable.");
  const response = await fetchBundle(new URL("/api/v1/diagnostics/export", base), {
    headers: { Authorization: `Bearer ${token}` },
    redirect: "error",
    signal: AbortSignal.timeout(30_000),
  });
  if (
    !response.ok ||
    !response.body ||
    response.headers.get("content-type")?.split(";")[0] !== "application/zip"
  ) {
    throw new Error("The backend could not export diagnostics.");
  }
  if (Number(response.headers.get("content-length")) > MAX_BYTES) {
    await response.body.cancel();
    throw new Error("Diagnostics exceeds the download limit.");
  }
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BYTES) {
        await reader.cancel();
        throw new Error("Diagnostics exceeds the download limit.");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const content = Buffer.concat(chunks, size);
  if (!content.subarray(0, 4).equals(Buffer.from([0x50, 0x4b, 0x03, 0x04]))) {
    throw new Error("The backend returned an invalid diagnostics archive.");
  }
  return content;
}

async function saveDiagnostics({ origin, token, window, dialog, log }) {
  const selection = await dialog.showSaveDialog(window, {
    title: "Export diagnostics",
    defaultPath: "open-friday-diagnostics.zip",
    filters: [{ name: "Diagnostics archive", extensions: ["zip"] }],
  });
  if (selection.canceled || !selection.filePath) return { saved: false };
  const content = await downloadDiagnostics(origin, token);
  const destination = selection.filePath;
  const temporary = `${destination}.${crypto.randomUUID()}.tmp`;
  try {
    await fs.writeFile(temporary, content, { flag: "wx", mode: 0o600 });
    await fs.rename(temporary, destination);
    return { saved: true };
  } finally {
    await fs
      .rm(temporary, { force: true })
      .catch((error) => log("Diagnostics cleanup failed", error.message));
  }
}

module.exports = { downloadDiagnostics, saveDiagnostics, MAX_BYTES };
