/** Fail early when the release toolchain is running on an unsupported Node.js. */

const [major = 0, minor = 0] = process.versions.node
  .split(".")
  .map((part) => Number.parseInt(part, 10));

if (major < 22 || (major === 22 && minor < 12)) {
  console.error(
    `[toolchain] Node.js 22.12.0 or newer is required; found ${process.versions.node}.`,
  );
  process.exit(1);
}

console.log(`[toolchain] Node.js ${process.versions.node}`);
