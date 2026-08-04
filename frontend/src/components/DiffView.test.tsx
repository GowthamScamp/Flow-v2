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

describe("DiffView", () => {
  it("shows counts and switches between unified and side-by-side layouts", () => {
    render(<DiffView diff={DIFF} />);

    expect(screen.getByRole("region", { name: "Unified file diff" })).toBeInTheDocument();
    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("−1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Side by side" }));

    expect(screen.getByRole("region", { name: "Side-by-side file diff" })).toBeInTheDocument();
    expect(screen.getByText("-const state = 'old';")).toBeInTheDocument();
    expect(screen.getByText("+const state = 'new';")).toBeInTheDocument();
  });
});
