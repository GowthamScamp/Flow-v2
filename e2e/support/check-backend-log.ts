/**
 * A browser run fails if the backend logged an error, even when every test passed.
 *
 * A test sees what reaches the page. A crash on the server side of a connection that
 * has already closed reaches nothing, and only ever showed up in this log (B-182).
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";

export default function checkBackendLog(): void {
  const runDir = process.env.E2E_RUN_DIR;
  if (!runDir) throw new Error("Run through the Playwright configuration.");
  const logs = path.join(runDir, "data", "logs");
  if (!existsSync(logs)) return;

  const errors = readdirSync(logs)
    .filter((name) => name.startsWith("backend.log"))
    .flatMap((name) => readFileSync(path.join(logs, name), "utf8").split("\n"))
    .filter((line) => /"level": "(ERROR|CRITICAL)"/.test(line));
  if (errors.length > 0) {
    const first = errors.slice(0, 5).map((line) => line.slice(0, 400));
    throw new Error(`The backend logged ${errors.length} error(s):\n${first.join("\n")}`);
  }
}
