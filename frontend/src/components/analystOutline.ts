/**
 * The analyst report scaffold the editor seeds a blank report with.
 *
 * This is a copy of `ANALYST_OUTLINE` in
 * `backend/app/tools/research/synthesize.py`, which is what the `synthesize`
 * tool tells the model to produce. The two have to say the same thing: a user
 * who starts a report by hand and a model that generates one must land on the
 * same structure, or the export, the citation map and the reader's
 * expectations all diverge depending on who wrote the report.
 *
 * There is no generated client to derive this from — the outline is prompt
 * text, not an API schema — so it is duplicated on purpose and pinned by
 * `backend/tests/test_analyst_outline_contract.py`, which reads this file and
 * fails if the two ever drift.
 */
export const ANALYST_OUTLINE = [
  "## Question",
  "Restate precisely what was asked, including any scope you had to assume.",
  "",
  "## Key findings",
  "The answer, as a short list. One finding per line, each carrying its [n].",
  "",
  "## Evidence",
  "A table with columns: Claim | Source | What the source actually says.",
  "Quote or closely paraphrase the source; do not restate your own finding.",
  "",
  "## Confidence",
  "High, Medium or Low, and the reason -- how many independent sources agree,",
  "how directly they address the question, and how recent they are.",
  "",
  "## Gaps and next steps",
  "What this research did not settle, and what would settle it. Say so",
  "explicitly rather than leaving a reader to infer completeness.",
].join("\n");

/** True when a report body carries nothing a reader could act on. */
export function isBlankReport(markdown: string): boolean {
  return markdown.trim().length === 0;
}
