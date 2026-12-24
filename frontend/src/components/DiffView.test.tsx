import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DiffView } from "./DiffView";

const DIFF = [
  "--- a/src/main.ts",
  "+++ b/src/main.ts",
  "@@ -1,2 +1,2 @@",
  "-const state = 'old';",
  "+const state = 'new';",
  " console.log(state);",
].join("\n");

/** Each row of the unified view as "number|text". */
function rows(): string[] {
  const region = screen.getByRole("region", { name: "Unified file diff" });
  return [...region.children].map(
    (row) => `${row.children[0].textContent}|${row.children[1].textContent}`,
  );
}

describe("DiffView", () => {
  it("shows counts and switches between unified and side-by-side layouts", () => {
    render(<DiffView diff={DIFF} />);

    expect(screen.getByRole("region", { name: "Unified file diff" })).toBeInTheDocument();
    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("−1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Side by side" }));

    expect(screen.getByRole("region", { name: "Side-by-side file diff" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Side by side" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByText("-const state = 'old';")).toBeInTheDocument();
    expect(screen.getByText("+const state = 'new';")).toBeInTheDocument();
  });

  // The rows were numbered 1, 2, 3 from the top of the diff, headers included,
  // so no number matched the file.
  it("numbers lines by where they are in the file", () => {
    render(
      <DiffView
        diff={["--- a/x.py", "+++ b/x.py", "@@ -40,3 +40,4 @@", " a", "-b", "+B", "+C", " d"].join(
          "\n",
        )}
      />,
    );
    expect(rows()).toEqual([
      "|--- a/x.py",
      "|+++ b/x.py",
      "|@@ -40,3 +40,4 @@",
      "40| a",
      "41|-b",
      "41|+B",
      "42|+C",
      "43| d",
    ]);
  });

  // A removed "-- comment" reads "--- comment", which looks like a file header.
  it("counts a removed SQL comment and an added +++ line as changes", () => {
    render(
      <DiffView
        diff={["--- a/q.sql", "+++ b/q.sql", "@@ -1,2 +1,2 @@", "--- old note", "+++ x", " y"].join(
          "\n",
        )}
      />,
    );
    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("−1")).toBeInTheDocument();
    expect(rows().slice(3, 5)).toEqual(["1|--- old note", "1|+++ x"]);
  });

  it("does not number the note where a long diff was cut", () => {
    render(<DiffView diff={`${DIFF}\n... (diff truncated, 12 more lines)`} />);
    expect(rows().at(-1)).toBe("|... (diff truncated, 12 more lines)");
  });
});
