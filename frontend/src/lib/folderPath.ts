/**
 * Whether two folder paths name the same folder, as the desktop's folder
 * picker returns them and as a workspace stores them.
 *
 * A trailing separator never matters. Windows and macOS file systems ignore
 * case and Windows takes either slash, so `C:\Repo\` and `c:/repo` are one
 * folder there. On Linux case is part of the name: `/home/a/Proj` and
 * `/home/a/proj` are two folders, and treating them as one would open the
 * wrong one.
 */
export function sameFolder(a: string, b: string, platform: string | undefined): boolean {
  return folderKey(a, platform) === folderKey(b, platform);
}

/** The last part of a folder path, for naming a workspace after it. */
export function folderName(path: string): string {
  return (
    path
      .replace(/[\\/]+$/, "")
      .split(/[\\/]/)
      .pop() ?? ""
  );
}

function folderKey(path: string, platform: string | undefined): string {
  const trimmed = path.replace(/[\\/]+$/, "");
  return platform === "linux" ? trimmed : trimmed.replace(/\\/g, "/").toLowerCase();
}
