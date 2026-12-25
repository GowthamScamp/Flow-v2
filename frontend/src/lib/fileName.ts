/**
 * A title as the name of a file: letters and digits of any script, spaces,
 * hyphens and underscores. Only Latin letters were kept, so a task named in
 * Tamil or Arabic was saved as "flow-export".
 */
export function fileNameOf(title: string, otherwise: string): string {
  const kept = title
    .normalize("NFC")
    // The joiners too: Indic and Persian words are written with them.
    .replace(/[^\p{L}\p{M}\p{N}_\- \u200c\u200d]+/gu, "")
    .trim();
  // By characters, not by UTF-16 units: half a pair is no letter.
  return Array.from(kept).slice(0, 60).join("").trim() || otherwise;
}
