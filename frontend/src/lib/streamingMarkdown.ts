/** Split only stable top-level blocks. Final answers always use one full parse.
 * Lists, quotes, indented code and open fences stay together until their end is
 * unambiguous. Reference definitions have document-wide meaning and use the
 * full parser even during streaming.
 */
export function streamingMarkdown(text: string): { settled: string[]; tail: string } {
  if (/(?:^|\n) {0,3}\[[^\]\n]+\]:/.test(text)) return { settled: [], tail: text };
  const settled: string[] = [];
  let start = 0;
  let offset = 0;
  let fence: string | null = null;
  let complex = false;
  let blank = false;
  let first = true;
  const commit = (end: number) => {
    const block = text.slice(start, end);
    if (block.trim()) settled.push(block);
    start = end;
    first = true;
    complex = false;
    blank = false;
  };
  for (const raw of text.match(/[^\n]*\n|[^\n]+$/g) ?? []) {
    const line = raw.replace(/\r?\n$/, "");
    const end = offset + raw.length;
    const complete = raw.endsWith("\n");
    const nested = /^(?: {4}|\t| {0,3}>| {0,3}(?:[-+*]|\d+[.)])\s)/.test(line);
    if (complex && blank && /^\S/.test(line) && !nested && complete) commit(offset);
    if (first && line.trim()) {
      complex = nested;
      first = false;
    }
    if (!complex) {
      const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
      if (fence) {
        if (
          marker &&
          marker[1][0] === fence[0] &&
          marker[1].length >= fence.length &&
          !marker[2].trim() &&
          complete
        ) {
          fence = null;
          commit(end);
        }
      } else if (marker) {
        fence = marker[1];
      } else if (!line.trim() && complete) {
        commit(end);
      }
    }
    blank = !line.trim();
    offset = end;
  }
  return { settled, tail: text.slice(start) };
}
