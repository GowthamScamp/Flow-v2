/** Fail early when a native package command is invoked on the wrong host OS. */

const expected = process.argv[2];

if (!expected || !["win32", "linux"].includes(expected)) {
  console.error("usage: node scripts/require-platform.mjs <win32|linux>");
  process.exit(2);
}

if (process.platform !== expected) {
  const requested = expected === "linux" ? "Ubuntu/Linux" : "Windows";
  console.error(
    `[package] ${requested} artifacts must be built on ${requested}. ` +
      `PyInstaller cannot cross-compile the embedded Python backend from ${process.platform}.`,
  );
  process.exit(1);
}

console.log(`[package] native platform confirmed: ${process.platform}`);
