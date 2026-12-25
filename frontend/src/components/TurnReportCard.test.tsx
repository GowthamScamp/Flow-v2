import { fireEvent, render, screen, within } from "@testing-library/react";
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
    useSession.setState({
      artifacts: [
        { id: "c1", run_id: "run-1", kind: "file_checkpoint", metadata: {} },
        { id: "turn-run-1", run_id: "run-1", kind: "turn_checkpoint", metadata: {} },
        { id: "c2", run_id: "run-2", kind: "file_checkpoint", metadata: {} },
      ] as never,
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
    // The Changes tab reads the same turn from the store.
    const [mine, turn, other] = useSession.getState().artifacts;
    expect(mine.metadata.reverted).toBe(true);
    expect(turn.metadata.rolled_back_at).toEqual(expect.any(Number));
    expect(other.metadata).toEqual({});
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  });

  it("can undo the roll back, and then offers it again", async () => {
    const plan = { restore: ["src/a.py"], remove: [], changed_since: [], left_out: [] };
    const done = { run_id: "run-1", restored: 1, removed: [], skipped: [], left_out: [] };
    vi.spyOn(backend, "previewRollback").mockResolvedValue(plan);
    vi.spyOn(backend, "rollbackTurn").mockResolvedValue({
      ...done,
      status: "rolled_back",
      undo_commit: "abc1234",
    });
    vi.spyOn(backend, "previewUndoRollback").mockResolvedValue({
      ...plan,
      changed_since: ["mine.py"],
    });
    const undo = vi
      .spyOn(backend, "undoRollback")
      .mockResolvedValue({ ...done, status: "rollback_undone" });
    // The turn's record reaches the window only when the session is opened again.
    useSession.setState({ artifacts: [] });
    show();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo changes" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo roll back" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(
      "Changed since the roll back, and lost if you undo it: mine.py.",
    );
    expect(undo).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo roll back" }));

    expect(await screen.findByText("Roll back undone: 1 file restored.")).toBeInTheDocument();
    expect(undo).toHaveBeenCalledWith("s1", "run-1");
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it("goes on offering to undo the roll back while there is more to undo", async () => {
    const plan = { restore: ["src/a.py"], remove: [], changed_since: [] };
    const done = { run_id: "run-1", restored: 1, removed: [] };
    vi.spyOn(backend, "previewUndoRollback").mockResolvedValue(plan);
    const undo = vi
      .spyOn(backend, "undoRollback")
      .mockResolvedValueOnce({ ...done, status: "rollback_undone", undo_commit: "first" })
      .mockResolvedValueOnce({ ...done, status: "rollback_undone", undo_commit: null });
    useSession.setState({
      artifacts: [
        {
          id: "turn-run-1",
          run_id: "run-1",
          kind: "turn_checkpoint",
          metadata: { rolled_back_at: 1, undo_commit: "second" },
        },
      ] as never,
    });
    show();
    const undoOnce = async () => {
      fireEvent.click(screen.getByRole("button", { name: "Undo roll back" }));
      const dialog = await screen.findByRole("alertdialog");
      fireEvent.click(within(dialog).getByRole("button", { name: "Undo roll back" }));
    };

    await undoOnce();
    expect(await screen.findByText(/There is more to undo/)).toBeInTheDocument();
    await undoOnce();
    expect(await screen.findByRole("button", { name: "Undo" })).toBeEnabled();
    expect(undo).toHaveBeenCalledTimes(2);
  });

  it("does not call a turn undone when every file had to stay", async () => {
    vi.spyOn(backend, "previewRollback").mockResolvedValue({
      restore: ["dev.db"],
      remove: [],
      changed_since: [],
    });
    vi.spyOn(backend, "rollbackTurn").mockResolvedValue({
      status: "rolled_back",
      run_id: "run-1",
      restored: 0,
      removed: [],
      skipped: ["dev.db"],
      undo_commit: null,
    });
    useSession.setState({ artifacts: [] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo changes" }));

    expect(await screen.findByText(/0 files restored, 1 left unchanged/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it("says when a file could not be put back", async () => {
    vi.spyOn(backend, "previewRollback").mockResolvedValue({
      restore: ["a.py", "open.xlsx"],
      remove: [],
      changed_since: [],
    });
    vi.spyOn(backend, "rollbackTurn").mockResolvedValue({
      status: "rolled_back",
      run_id: "run-1",
      restored: 1,
      removed: [],
      skipped: ["open.xlsx"],
    });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo changes" }));
    expect(
      await screen.findByText(
        "Undone: 1 file restored, 1 left unchanged (behind a link, or open in another program).",
      ),
    ).toBeInTheDocument();
  });

  it("cannot undo while a run is working", () => {
    useSession.setState({ busy: true });
    show();
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });
});
