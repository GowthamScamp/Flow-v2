/** Fail early when the release toolchain is running on an unsupported Node.js. */

const [major = 0, minor = 0] = process.versions.node
  .split(".")
  .map((part) => Number.parseInt(part, 10));

if (!((major === 22 && minor >= 13) || major >= 24)) {
  console.error(
    `[toolchain] Node.js 22.13+ (22.x) or 24+ is required; found ${process.versions.node}.`,
  );
  process.exit(1);
}

console.log(`[toolchain] Node.js ${process.versions.node}`);
