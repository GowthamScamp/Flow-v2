/** Check that compatibility-wrapped plugins still reject known defects. */
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { ESLint } from "eslint";

const engine = new ESLint({
  cwd: fileURLToPath(new URL("../../", import.meta.url)),
  overrideConfigFile: fileURLToPath(new URL("../../eslint.config.mjs", import.meta.url)),
});
const probes = [
  { rule: "jsx-a11y/alt-text", code: "export function Probe() { return <img src='x' />; }" },
  {
    rule: "react-hooks/exhaustive-deps",
    code: "import { useEffect } from 'react'; export function Probe({ value }: { value: string }) { useEffect(() => { console.log(value); }, []); return null; }",
  },
  {
    rule: "react-hooks/rules-of-hooks",
    code: "import { useState } from 'react'; export function Probe({ active }: { active: boolean }) { if (active) { useState(0); } return null; }",
  },
];
for (const probe of probes) {
  const [result] = await engine.lintText(probe.code, {
    filePath: fileURLToPath(new URL("../src/lint-probe.tsx", import.meta.url)),
  });
  assert.equal(result.fatalErrorCount, 0, "probe should parse without plugin crashes");
  assert.ok(
    result.messages.some((message) => message.ruleId === probe.rule),
    `${probe.rule} did not detect the defect`,
  );
}
console.log("Lint toolchain: accessibility and hook compatibility probes passed.");
