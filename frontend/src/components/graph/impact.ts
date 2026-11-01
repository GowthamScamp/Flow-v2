import type { CodeGraphImpact } from "../../api/types";

/**
 * Turning an impact result into what someone about to change code needs: which
 * tests to run, and what depends on it, by folder. Pure, so tested directly.
 */

export interface ImpactView {
  kind: "impact" | "changes";
  /** What was asked about: a name, or "Your changes". */
  title: string;
  subject: string;
  data: CodeGraphImpact;
}

export interface FolderGroup {
  folder: string;
  files: string[];
}

function folderOf(path: string): string {
  const slash = path.lastIndexOf("/");
  return slash === -1 ? "(root)" : path.slice(0, slash);
}

/** Dependents that are not tests or the changed files, largest folder first. */
export function dependentsByFolder(impact: CodeGraphImpact): FolderGroup[] {
  const leaveOut = new Set([...impact.tests, ...impact.changed]);
  const groups = new Map<string, string[]>();
  for (const path of impact.files) {
    if (leaveOut.has(path)) continue;
    const folder = folderOf(path);
    groups.set(folder, [...(groups.get(folder) ?? []), path]);
  }
  return [...groups.entries()]
    .map(([folder, files]) => ({ folder, files: [...files].sort() }))
    .sort((a, b) => b.files.length - a.files.length || a.folder.localeCompare(b.folder));
}

/** The prompt "Ask in chat" puts in the composer for an impact. */
export function impactPrompt(view: ImpactView): string {
  const tests = view.data.tests.slice(0, 12);
  const named = tests.length
    ? ` The tests that cover it: ${tests.join(", ")}${
        view.data.tests.length > tests.length
          ? ` and ${view.data.tests.length - tests.length} more`
          : ""
      }.`
    : " No test files cover it.";
  if (view.kind === "changes") {
    return `These files have changed: ${view.subject}. The code graph says ${view.data.file_count} files can be affected.${named} Review what could break, then run the relevant tests and report what you find.`;
  }
  return `I am about to change ${view.subject}. The code graph says ${view.data.file_count} files depend on it.${named} Which of them are really at risk, what should I check, and which tests should run first?`;
}

/** The paths `git status --short` lists, as the code graph names them. */
export function pathsFromGitStatus(lines: readonly string[]): string[] {
  const paths: string[] = [];
  for (const line of lines) {
    // "!! [status truncated…]" and ignored files are not changes.
    if (line.length < 4 || line.startsWith("!!")) continue;
    let path = line.slice(3).trim();
    const renamed = path.indexOf(" -> ");
    if (renamed !== -1) path = path.slice(renamed + 4);
    if (path.startsWith('"') && path.endsWith('"')) path = path.slice(1, -1);
    // An untracked folder is not a file the graph knows.
    if (path && !path.endsWith("/")) paths.push(path.replace(/\\/g, "/"));
  }
  return paths;
}
