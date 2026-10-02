/**
 * Opt-in qualification for the built-in FastEmbed + embedded-Qdrant path.
 *
 * This launches the frozen backend directly, with isolated data/model folders,
 * and drives the authenticated document-library API. Normal offline builds do
 * not call it because a first run downloads the embedding model.
 */

import { spawn, spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  rmSync,
} from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const projectDir = path.resolve(here, "..");
const packaged = process.argv.includes("--packaged");
const targetIndex = process.argv.indexOf("--backend");
const explicitBackend = targetIndex >= 0 ? process.argv[targetIndex + 1] : null;

const STARTUP_TIMEOUT_MS = 60_000;
const INDEX_TIMEOUT_MS = 10 * 60_000;
const REQUEST_TIMEOUT_MS = 30_000;
const SHUTDOWN_TIMEOUT_MS = 5_000;
const MAX_DIAGNOSTIC_CHARS = 8_000;

if (process.env.CODECHAT_RUN_LIVE_FASTEMBED?.trim() !== "1") {
  console.error(
    "[local-rag-check] not executed: set CODECHAT_RUN_LIVE_FASTEMBED=1 to permit the real model download"
  );
  process.exit(2);
}
if (targetIndex >= 0 && (!explicitBackend || explicitBackend.startsWith("--"))) {
  console.error("[local-rag-check] --backend requires an executable path");
  process.exit(2);
}
if (!packaged && !explicitBackend) {
  console.error("[local-rag-check] pass --packaged or --backend <executable>");
  process.exit(2);
}

function packagedBackend() {
  if (process.platform === "win32") {
    return path.join(
      projectDir,
      "release",
      "win-unpacked",
      "resources",
      "backend",
      "open-friday-server.exe"
    );
  }
  return path.join(
    projectDir,
    "release",
    "linux-unpacked",
    "resources",
    "backend",
    "open-friday-server"
  );
}

const backend = path.resolve(explicitBackend || packagedBackend());
if (!existsSync(backend)) {
  console.error(`[local-rag-check] packaged backend not found: ${backend}`);
  process.exit(1);
}

const scratch = mkdtempSync(path.join(os.tmpdir(), "open-friday-rag-smoke-"));
const dataDir = path.join(scratch, "data");
const workspaceDir = path.join(scratch, "workspace");
const modelCache = path.join(scratch, "fastembed-cache");
for (const directory of [dataDir, workspaceDir, modelCache]) {
  mkdirSync(directory, { recursive: true });
}

const env = {
  ...process.env,
  DATA_DIR: dataDir,
  WORKSPACE_DIR: workspaceDir,
  FASTEMBED_CACHE_PATH: modelCache,
};
delete env.OPEN_FRIDAY_AUTH_TOKEN;
delete env.OPEN_FRIDAY_ALLOW_NO_AUTH;

let diagnostics = "";
const child = spawn(backend, ["--host", "127.0.0.1", "--port", "0"], {
  cwd: projectDir,
  env,
  detached: process.platform !== "win32",
  stdio: ["ignore", "pipe", "pipe"],
  windowsHide: true,
});

function redactDiagnostics(value) {
  return value
    .replace(/("token"\s*:\s*")[^"]*(")/gi, "$1[REDACTED]$2")
    .replace(/(authorization\s*:\s*bearer\s+)\S+/gi, "$1[REDACTED]");
}

function appendDiagnostic(chunk) {
  diagnostics = redactDiagnostics(`${diagnostics}${chunk.toString()}`).slice(
    -MAX_DIAGNOSTIC_CHARS
  );
}

child.stderr.on("data", appendDiagnostic);

function readyHandshake() {
  return new Promise((resolve, reject) => {
    let stdout = "";
    const timer = setTimeout(
      () => reject(new Error("backend readiness timed out")),
      STARTUP_TIMEOUT_MS
    );
    const cleanup = () => {
      clearTimeout(timer);
      child.stdout.off("data", onData);
      child.off("error", onError);
      child.off("exit", onExit);
    };
    const onError = (error) => {
      cleanup();
      reject(error);
    };
    const onExit = (code) => {
      cleanup();
      reject(new Error(`backend exited before readiness (code ${code})`));
    };
    const onData = (chunk) => {
      const text = chunk.toString();
      appendDiagnostic(text);
      stdout += text;
      for (const line of stdout.split(/\r?\n/)) {
        if (!line.startsWith("OPEN_FRIDAY_READY ")) continue;
        try {
          const ready = JSON.parse(line.slice("OPEN_FRIDAY_READY ".length));
          if (!ready.port || !ready.token) {
            throw new Error("readiness handshake omitted port or token");
          }
          cleanup();
          resolve(ready);
        } catch (error) {
          cleanup();
          reject(error);
        }
        return;
      }
      if (stdout.length > MAX_DIAGNOSTIC_CHARS) {
        stdout = stdout.slice(-MAX_DIAGNOSTIC_CHARS);
      }
    };
    child.stdout.on("data", onData);
    child.once("error", onError);
    child.once("exit", onExit);
  });
}

async function request(origin, token, pathname, options = {}) {
  const response = await fetch(`${origin}${pathname}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
    signal: AbortSignal.timeout(options.timeoutMs || REQUEST_TIMEOUT_MS),
  });
  const text = await response.text();
  if (!response.ok) {
    throw new Error(
      `${options.method || "GET"} ${pathname} returned ${response.status}: ${text.slice(0, 2_000)}`
    );
  }
  if (!text) return null;
  return JSON.parse(text);
}

async function waitForHealth(origin, token) {
  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  let lastError = null;
  while (Date.now() < deadline) {
    try {
      await request(origin, token, "/health", { timeoutMs: 2_000 });
      return;
    } catch (error) {
      lastError = error;
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
  }
  throw lastError || new Error("backend health timed out");
}

function waitForExit(timeoutMs) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(done, timeoutMs);
    function done() {
      clearTimeout(timer);
      child.off("exit", done);
      resolve();
    }
    child.once("exit", done);
  });
}

async function stopBackend() {
  if (!child.pid) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/pid", String(child.pid), "/t", "/f"], {
      windowsHide: true,
      stdio: "ignore",
      timeout: SHUTDOWN_TIMEOUT_MS,
    });
  } else {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      // The backend already exited.
    }
  }
  await waitForExit(SHUTDOWN_TIMEOUT_MS);
  await new Promise((resolve) => setTimeout(resolve, 500));
}

async function qualify() {
  const ready = await readyHandshake();
  const origin = `http://${ready.host || "127.0.0.1"}:${ready.port}`;
  await waitForHealth(origin, ready.token);

  const settings = await request(origin, ready.token, "/api/v1/settings");
  settings.memory.enabled = true;
  settings.memory.backend = "local";
  settings.privacy.vector_memory_enabled = true;
  if (process.env.QDRANT_EMBEDDING_MODEL?.trim()) {
    settings.memory.embedding_model = process.env.QDRANT_EMBEDDING_MODEL.trim();
  }
  await request(origin, ready.token, "/api/v1/settings", {
    method: "PUT",
    body: JSON.stringify(settings),
  });

  const marker = `open Friday packaged local RAG qualification ${randomUUID()}`;
  const created = await request(origin, ready.token, "/api/v1/documents", {
    method: "POST",
    body: JSON.stringify({
      filename: "local-rag-qualification.txt",
      media_type: "text/plain",
      content_base64: Buffer.from(marker, "utf8").toString("base64"),
    }),
    timeoutMs: INDEX_TIMEOUT_MS,
  });
  if (created.status !== "ready" || created.chunk_count < 1) {
    throw new Error(`document did not become ready: ${JSON.stringify(created)}`);
  }

  const chunks = await request(
    origin,
    ready.token,
    `/api/v1/documents/${encodeURIComponent(created.id)}/chunks`
  );
  if (!chunks.chunks?.some((chunk) => chunk.text.includes(marker))) {
    throw new Error("indexed document content could not be retrieved");
  }

  await request(
    origin,
    ready.token,
    `/api/v1/documents/${encodeURIComponent(created.id)}`,
    { method: "DELETE" }
  );
  const remaining = await request(origin, ready.token, "/api/v1/documents");
  if (remaining.documents?.some((document) => document.id === created.id)) {
    throw new Error("qualified document remained after deletion");
  }
}

let ok = false;
try {
  console.log(`[local-rag-check] launching frozen backend: ${backend}`);
  await qualify();
  ok = true;
  console.log(
    "[local-rag-check] PASS — model download, inference, embedded Qdrant indexing, authenticated retrieval, and deletion completed."
  );
} catch (error) {
  console.error(`[local-rag-check] FAIL — ${error.message}`);
  if (diagnostics.trim()) console.error(diagnostics.slice(-MAX_DIAGNOSTIC_CHARS));
} finally {
  await stopBackend();
  try {
    rmSync(scratch, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch (error) {
    console.error(`[local-rag-check] temporary cleanup failed: ${error.message}`);
    ok = false;
  }
}

process.exitCode = ok ? 0 : 1;
