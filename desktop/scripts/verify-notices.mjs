/** Fail a release whose third-party notices do not match what it ships. */
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const python = path.join(root, "backend", ".release-venv", "Scripts", "python.exe");
const result = spawnSync(python, [path.join(root, "scripts", "generate-notices.py"), "--check"], {
  cwd: root,
  stdio: "inherit",
});
if (result.error) throw result.error;
process.exit(result.status ?? 1);
