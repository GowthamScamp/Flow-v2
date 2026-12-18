/**
 * Prepare the isolated Python environment used by tests and PyInstaller.
 *
 * Release builds must never inherit an arbitrary checkout venv or global Python
 * site-packages. The environment is rebuilt when the reviewed inputs, Python
 * interpreter, platform, or installed package set changes.
 */

import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, "..", "..", "backend");
const releaseVenv = path.resolve(backendDir, ".release-venv");
const expectedVenv = path.join(backendDir, ".release-venv");
const windows = process.platform === "win32";
const releasePython = path.join(
  releaseVenv,
  windows ? "Scripts" : "bin",
  windows ? "python.exe" : "python",
);
const stampFile = path.join(releaseVenv, ".flow-release-environment.json");
const requirementFile = windows ? "requirements-dev.lock" : "requirements-ubuntu.txt";
const configuredPython = process.env.FLOW_BUILD_PYTHON?.trim();
if (configuredPython && (!path.isAbsolute(configuredPython) || !existsSync(configuredPython))) {
  throw new Error("FLOW_BUILD_PYTHON must point to an existing absolute Python executable");
}
const sourcePython = configuredPython || (windows ? "py" : "python3");
const sourcePythonArgs = !configuredPython && sourcePython === "py" ? ["-3"] : [];
const inputFiles = [
  "pyproject.toml",
  "requirements.lock",
  "requirements-dev.lock",
  ...(windows ? [] : ["requirements-ubuntu.txt"]),
];

if (releaseVenv !== expectedVenv || path.dirname(releaseVenv) !== backendDir) {
  throw new Error(`refusing to manage unexpected release environment path: ${releaseVenv}`);
}

function run(command, args, options = {}) {
  const env = { ...process.env, PIP_DISABLE_PIP_VERSION_CHECK: "1", PYTHONNOUSERSITE: "1" };
  for (const name of ["PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"]) {
    delete env[name];
  }
  const result = spawnSync(command, args, {
    cwd: backendDir,
    encoding: options.capture ? "utf8" : undefined,
    stdio: options.capture ? ["ignore", "pipe", "pipe"] : "inherit",
    env,
  });
  if (result.status !== 0) {
    if (options.capture && result.stderr) process.stderr.write(result.stderr);
    const detail = result.error ? `: ${result.error.message}` : "";
    throw new Error(
      `${command} ${args.join(" ")} failed with status ${result.status ?? "unknown"}${detail}`,
    );
  }
  return options.capture ? result.stdout.trim() : "";
}

function pythonIdentity(command) {
  const raw = run(
    command,
    [
      ...sourcePythonArgs,
      "-c",
      [
        "import json, platform, sys",
        "print(json.dumps({'executable': sys.executable, 'implementation': platform.python_implementation(), 'version': platform.python_version()}))",
      ].join("; "),
    ],
    { capture: true },
  );
  let identity;
  try {
    identity = JSON.parse(raw);
  } catch {
    throw new Error(`could not inspect the configured Python interpreter: ${raw}`);
  }
  const match = /^(\d+)\.(\d+)\.(\d+)/.exec(identity.version ?? "");
  if (!match) throw new Error(`could not parse Python version: ${identity.version ?? raw}`);
  const [, major, minor] = match.map(Number);
  // backend/pyproject.toml's requires-python.
  if (major !== 3 || minor < 12) {
    throw new Error(`Python 3.12 or newer is required; found ${identity.version}`);
  }
  return identity;
}

function environmentFingerprint(sourceIdentity) {
  const hash = createHash("sha256");
  hash.update(
    `platform=${process.platform}\narch=${process.arch}\npython=${JSON.stringify(sourceIdentity)}\n`,
  );
  for (const relative of inputFiles) {
    hash.update(`file=${relative}\n`);
    hash.update(readFileSync(path.join(backendDir, relative)));
  }
  return hash.digest("hex");
}

function frozenPackages() {
  return run(releasePython, ["-m", "pip", "freeze", "--all"], { capture: true })
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .sort((left, right) => left.localeCompare(right))
    .join("\n");
}

function readStamp() {
  try {
    return JSON.parse(readFileSync(stampFile, "utf8"));
  } catch {
    return null;
  }
}

function removeReleaseVenv() {
  if (!existsSync(releaseVenv)) return;
  console.log(`[backend-env] removing stale generated environment ${releaseVenv}`);
  rmSync(releaseVenv, { recursive: true, force: true, maxRetries: 8, retryDelay: 500 });
}

const sourceIdentity = pythonIdentity(sourcePython);
const sourceVersion = `Python ${sourceIdentity.version} (${sourceIdentity.implementation})`;
const fingerprint = environmentFingerprint(sourceIdentity);
const existingStamp = readStamp();
let reusable = existsSync(releasePython) && existingStamp?.fingerprint === fingerprint;

if (reusable) {
  try {
    reusable = existingStamp.packages === frozenPackages();
  } catch {
    reusable = false;
  }
}

if (!reusable) {
  removeReleaseVenv();
  console.log(`[backend-env] creating clean release environment with ${sourceVersion}`);
  run(sourcePython, [...sourcePythonArgs, "-m", "venv", releaseVenv]);
  run(releasePython, ["-m", "pip", "install", "-r", requirementFile]);
  run(releasePython, ["-m", "pip", "check"]);

  const packages = frozenPackages();
  const forbidden = packages
    .split("\n")
    .filter((line) => /(^|[#/=])(anthropic|chromadb|code[_-]chat[_-]backend)(==|@|$)/i.test(line));
  if (forbidden.length) {
    throw new Error(
      `removed provider/vector packages entered the release environment: ${forbidden.join(", ")}`,
    );
  }

  const temporaryStamp = `${stampFile}.tmp`;
  mkdirSync(releaseVenv, { recursive: true });
  writeFileSync(
    temporaryStamp,
    `${JSON.stringify({ fingerprint, python: sourceIdentity, requirements: requirementFile, packages }, null, 2)}\n`,
    "utf8",
  );
  renameSync(temporaryStamp, stampFile);
} else {
  console.log(`[backend-env] reusing verified clean environment ${releaseVenv}`);
}

console.log(`[backend-env] ready -> ${releasePython}`);
