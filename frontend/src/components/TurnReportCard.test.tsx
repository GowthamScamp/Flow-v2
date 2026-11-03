import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { useSession, type TurnReportItem } from "../store/session";
import { ConfirmProvider } from "./ConfirmDialog";
import { TurnReportCard } from "./TurnReportCard";

const ITEM: TurnReportItem = {
  kind: "turn_report",
  id: "r1",
  runId: "run-1",
  files: [
    { path: "src/a.py", added: 3, removed: 1 },
    { path: "logo.png", added: null, removed: null },
  ],
  fileCount: 4,
  added: 12,
  removed: 3,
  checks: "passed",
};

function show(item: TurnReportItem = ITEM) {
  return render(
    <ConfirmProvider>
      <TurnReportCard item={item} />
    </ConfirmProvider>,
  );
}

describe("TurnReportCard", () => {
  beforeEach(() => {
    useSession.setState({ sessionId: "s1", busy: false });
  });

  it("says what changed and how the checks went", () => {
    show();
    const card = screen.getByRole("region", { name: "What this turn changed" });
    expect(card).toHaveTextContent("4 files changed");
    expect(card).toHaveTextContent("+12 −3");
    expect(card).toHaveTextContent("checks pass");
    expect(card).toHaveTextContent("src/a.py");
    expect(card).toHaveTextContent("binary");
    expect(card).toHaveTextContent("and 2 more");
  });

  it("says one file, and nothing about checks that did not come into it", () => {
    show({ ...ITEM, fileCount: 1, checks: null });
    const card = screen.getByRole("region", { name: "What this turn changed" });
    expect(card).toHaveTextContent("1 file changed");
    expect(card).not.toHaveTextContent("checks");
  });

  it("undoes only after saying what would change", async () => {
    const preview = vi.spyOn(backend, "previewRollback").mockResolvedValue({
      restore: ["src/a.py"],
      remove: [],
      changed_since: ["mine.py"],
    });
    const rollback = vi.spyOn(backend, "rollbackTurn").mockResolvedValue({
      status: "rolled_back",
      run_id: "run-1",
      restored: 1,
      removed: [],
      skipped: [],
    });
    show();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(preview).toHaveBeenCalledWith("s1", "run-1");
    expect(dialog).toHaveTextContent("mine.py");
    expect(rollback).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Undo changes" }));

    expect(await screen.findByText("Undone: 1 file restored.")).toBeInTheDocument();
    expect(rollback).toHaveBeenCalledWith("s1", "run-1");
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });

  it("cannot undo while a run is working", () => {
    useSession.setState({ busy: true });
    show();
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });
});
