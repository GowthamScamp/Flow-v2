import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * `content-visibility: auto` collapses off-screen content to
 * `contain-intrinsic-size`. The transcript rows are measured by the
 * virtualizer's ResizeObserver, so that collapse is reported as the row's real
 * height: total scroll height then changes as a function of what is on screen,
 * which fights the reader's own scrolling. The property is invisible in review
 * and its damage only shows up in a long transcript, so pin it here.
 *
 * Read from disk rather than imported: Vitest stubs CSS modules with an empty
 * string, and the `?raw` query does not opt out of that.
 */
function rules(name: string): string[] {
  const source = readFileSync(join(process.cwd(), "src", "styles", name), "utf8");
  // Comments are stripped so the assertions test declarations, not prose — these
  // rules are documented using the very property names they must not contain.
  return source.replace(/\/\*[\s\S]*?\*\//g, "").split("}");
}

describe("transcript measurement", () => {
  it("keeps content-visibility off the virtualizer-measured rows", () => {
    const measured = rules("chat.css").filter((rule) =>
      /\.transcript-item|\.virtual-transcript-row/.test(rule)
    );

    expect(measured.length).toBeGreaterThan(0);
    for (const rule of measured) {
      expect(rule).not.toMatch(/content-visibility\s*:/);
      expect(rule).not.toMatch(/contain-intrinsic-size\s*:/);
    }
  });

  it("stops the conversation list scrolling sideways", () => {
    // `overflow-y: auto` alone makes `overflow-x` compute to `auto`, so a single
    // over-wide row lets the reader scroll conversation titles out of view.
    const rule = rules("shell.css").find((block) => block.includes(".sidebar-scroll"));

    expect(rule).toBeDefined();
    expect(rule).toMatch(/overflow-x\s*:\s*hidden/);
  });

  it("stops the transcript scrolling sideways", () => {
    // Worse here than in the sidebar: the rows are `position: absolute` with
    // `left: 0; right: 0`, so they are sized to the scroller and do not widen
    // with it. Scrolling right reveals blank space, not the clipped text.
    const rule = rules("chat.css").find((block) => block.includes(".conversation-scroll"));

    expect(rule).toBeDefined();
    expect(rule).toMatch(/overflow-x\s*:\s*hidden/);
  });

  it("lets unbreakable strings in an answer wrap", () => {
    // `white-space: pre-wrap` wraps only at soft-wrap opportunities. A URL, an
    // absolute path, or a hex digest offers none, so without this the paragraph
    // is wider than the transcript and the tail is unreachable.
    const rule = rules("chat.css").find(
      (block) => /\.markdown-message\s+p\b/.test(block) && /overflow-wrap/.test(block)
    );

    expect(rule).toBeDefined();
    expect(rule).toMatch(/overflow-wrap\s*:\s*(anywhere|break-word)/);
  });

  it("gives wide tables their own scroll container", () => {
    const rule = rules("chat.css").find((block) =>
      block.includes(".markdown-table-scroll")
    );

    expect(rule).toBeDefined();
    expect(rule).toMatch(/overflow-x\s*:\s*auto/);
  });
});
