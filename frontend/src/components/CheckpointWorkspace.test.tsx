import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ArtifactRecord } from "../api/types";
import { useSession } from "../store/session";
import { CheckpointWorkspace } from "./CheckpointWorkspace";
import { ConfirmProvider } from "./ConfirmDialog";

vi.mock("../api/client", () => ({
  backend: {
    revertCheckpoint: vi.fn(),
    rollbackTurn: vi.fn(),
    previewRollback: vi.fn(),
    previewUndoRollback: vi.fn(),
    undoRollback: vi.fn(),
  },
}));

function checkpoint(
  id: string,
  path: string,
  runId: string | null,
  createdAt: number,
  reverted = false,
): ArtifactRecord {
  return {
    id,
    session_id: "s1",
    run_id: runId,
    kind: "file_checkpoint",
    title: path,
    content: "before",
    metadata: { path, diff: `--- a/${path}\n+++ b/${path}`, reverted, before_exists: true },
    created_at: createdAt,
    updated_at: createdAt,
  };
}

function show(artifacts: ArtifactRecord[]) {
  useSession.setState({ artifacts });
  return render(
    <ConfirmProvider>
      <CheckpointWorkspace sessionId="s1" />
    </ConfirmProvider>,
  );
}

/** Click through the confirmation the destructive actions open. */
async function confirmDialog(label: RegExp) {
  fireEvent.click(await screen.findByRole("button", { name: label }));
}

describe("CheckpointWorkspace", () => {
  beforeEach(() => {
    vi.mocked(backend.revertCheckpoint)
      .mockReset()
      .mockImplementation(
        async (_session: string, id: string) =>
          ({
            path: `file-${id}`,
            deleted: false,
            metadata: { path: `file-${id}`, reverted: true },
          }) as never,
      );
    useSession.setState({ artifacts: [] });
  });

  it("says so when nothing has been changed", () => {
    show([]);

    expect(screen.getByText("No changed files")).toBeInTheDocument();
  });

  it("groups checkpoints by the turn that produced them", () => {
    show([
      checkpoint("a", "one.ts", "run-1", 1),
      checkpoint("b", "two.ts", "run-1", 2),
      checkpoint("c", "three.ts", "run-2", 3),
    ]);

    // Numbered by when each turn happened, whatever order the rows arrive in:
    // run-1 came first, so it is Turn 1.
    expect(screen.getByText(/Turn 1 · 2 files/)).toBeInTheDocument();
    expect(screen.getByText(/Turn 2 · 1 file$/)).toBeInTheDocument();
  });

  it("keeps a turn together after a revert moves one of its files to the top", () => {
    // The backend lists artifacts by last update, and a revert re-saves its
    // checkpoint -- so after a reload a reverted file comes first, ahead of
    // newer turns. Grouping consecutive rows then split its turn in two, and
    // both halves carried the same React key.
    show([
      { ...checkpoint("a", "one.ts", "run-1", 1, true), updated_at: 9 },
      checkpoint("c", "three.ts", "run-2", 3),
      checkpoint("b", "two.ts", "run-1", 2),
    ]);

    expect(screen.getByText(/Turn 2 · 1 file$/)).toBeInTheDocument();
    expect(screen.getByText(/Turn 1 · 2 files/)).toBeInTheDocument();
    expect(screen.queryByText(/Turn 3/)).not.toBeInTheDocument();
  });

  it("offers a turn revert only where there is more than one file left to undo", () => {
    show([
      checkpoint("a", "one.ts", "run-1", 1),
      checkpoint("b", "two.ts", "run-1", 2),
      checkpoint("c", "three.ts", "run-2", 3),
    ]);

    // One turn has two pending files; the other has a single file, which the
    // per-file button beside the diff already covers.
    expect(screen.getAllByRole("button", { name: /Revert turn/ })).toHaveLength(1);
  });

  it("reverts a whole turn newest first, which is the only order that succeeds", async () => {
    // A turn that edits the same file twice leaves two checkpoints whose
    // preimages chain. Restoring the oldest first fails the newer one's
    // integrity check, and the backend answers with `checkpoint_conflict`
    // rather than overwriting — so the order here is load-bearing, not cosmetic.
    show([
      checkpoint("first", "app.ts", "run-1", 100),
      checkpoint("second", "app.ts", "run-1", 200),
    ]);

    fireEvent.click(screen.getByRole("button", { name: /Revert turn/ }));
    await confirmDialog(/Revert turn/);

    await waitFor(() => expect(backend.revertCheckpoint).toHaveBeenCalledTimes(2));
    expect(vi.mocked(backend.revertCheckpoint).mock.calls.map((call) => call[1])).toEqual([
      "second",
      "first",
    ]);
  });

  it("skips files already reverted rather than conflicting on them", async () => {
    show([
      checkpoint("a", "one.ts", "run-1", 1, true),
      checkpoint("b", "two.ts", "run-1", 2),
      checkpoint("c", "three.ts", "run-1", 3),
    ]);

    fireEvent.click(screen.getByRole("button", { name: /Revert turn/ }));
    await confirmDialog(/Revert turn/);

    await waitFor(() => expect(backend.revertCheckpoint).toHaveBeenCalledTimes(2));
    expect(vi.mocked(backend.revertCheckpoint).mock.calls.map((call) => call[1])).toEqual([
      "c",
      "b",
    ]);
  });

  it("reports how far a partly applied turn revert got", async () => {
    // "Failed" alone would leave the user unable to tell whether the workspace
    // is original, fully reverted, or halfway between the two.
    vi.mocked(backend.revertCheckpoint)
      .mockResolvedValueOnce({
        path: "three.ts",
        deleted: false,
        metadata: { reverted: true },
      } as never)
      .mockRejectedValueOnce(new Error("checkpoint_conflict: two.ts changed since"));

    show([checkpoint("b", "two.ts", "run-1", 2), checkpoint("c", "three.ts", "run-1", 3)]);

    fireEvent.click(screen.getByRole("button", { name: /Revert turn/ }));
    await confirmDialog(/Revert turn/);

    expect(await screen.findByRole("status")).toHaveTextContent(
      /Reverted 1 of 2 files, then stopped/,
    );
  });

  it("says plainly when a turn revert changed nothing at all", async () => {
    vi.mocked(backend.revertCheckpoint).mockRejectedValue(new Error("session is gone"));

    show([checkpoint("b", "two.ts", "run-1", 2), checkpoint("c", "three.ts", "run-1", 3)]);

    fireEvent.click(screen.getByRole("button", { name: /Revert turn/ }));
    await confirmDialog(/Revert turn/);

    expect(await screen.findByRole("status")).toHaveTextContent(/Nothing was reverted/);
  });

  it("does nothing when the confirmation is declined", async () => {
    show([checkpoint("b", "two.ts", "run-1", 2), checkpoint("c", "three.ts", "run-1", 3)]);

    fireEvent.click(screen.getByRole("button", { name: /Revert turn/ }));
    await confirmDialog(/Cancel/);

    await waitFor(() => expect(backend.revertCheckpoint).not.toHaveBeenCalled());
  });

  const snapshotted = () => [
    checkpoint("a", "one.ts", "run-1", 1),
    {
      id: "turn-run-1",
      session_id: "s1",
      run_id: "run-1",
      kind: "turn_checkpoint",
      title: "Turn",
      content: "",
      metadata: { commit: "abc1234", workspace: "C:/ws" },
      created_at: 1,
      updated_at: 1,
    },
  ];

  it("says what a rollback will change before it happens", async () => {
    vi.mocked(backend.previewRollback).mockResolvedValue({
      restore: ["one.ts", "two.ts"],
      remove: ["new.ts"],
      changed_since: [],
    });
    show(snapshotted());

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("2 files restored, 1 file removed. Removed: new.ts.");
    expect(dialog).not.toHaveTextContent("lost if you roll back");
    expect(backend.rollbackTurn).not.toHaveBeenCalled();
    await confirmDialog(/Cancel/);
  });

  it("warns about edits made after the turn, which a rollback would lose", async () => {
    vi.mocked(backend.previewRollback).mockResolvedValue({
      restore: ["one.ts", "mine.ts"],
      remove: [],
      changed_since: ["mine.ts", "a.ts", "b.ts", "c.ts", "d.ts", "e.ts", "f.ts"],
    });
    show(snapshotted());

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(
      "Changed since this turn ended, and lost if you roll back: mine.ts, a.ts, b.ts, c.ts, d.ts and 2 more.",
    );
    await confirmDialog(/Cancel/);
  });

  it("cannot open a second dialog while the preview loads", async () => {
    let answer: (value: {
      restore: string[];
      remove: string[];
      changed_since: string[];
    }) => void = () => undefined;
    vi.mocked(backend.previewRollback)
      .mockReset()
      .mockImplementation(
        () =>
          new Promise((resolve) => {
            answer = resolve;
          }),
      );
    show(snapshotted());

    const button = screen.getByRole("button", { name: /Roll back turn/ });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(backend.previewRollback).toHaveBeenCalledTimes(1);

    answer({ restore: ["one.ts"], remove: [], changed_since: [] });
    await screen.findByRole("alertdialog");
    await confirmDialog(/Cancel/);
  });

  it("does not ask when there is nothing to roll back", async () => {
    vi.mocked(backend.previewRollback).mockResolvedValue({
      restore: [],
      remove: [],
      changed_since: [],
    });
    show(snapshotted());

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));

    expect(await screen.findByText(/Nothing to roll back/)).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.rollbackTurn).not.toHaveBeenCalled();
  });

  it("says so when the snapshot is no longer kept", async () => {
    vi.mocked(backend.previewRollback).mockRejectedValue(
      new Error("This turn's snapshot is no longer kept."),
    );
    show(snapshotted());

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));

    expect(await screen.findByText(/no longer kept/)).toBeInTheDocument();
    expect(backend.rollbackTurn).not.toHaveBeenCalled();
  });

  it("says which paths a turn rollback left as they were", async () => {
    // B-066: a rollback no longer acts through a link, and reports what it
    // left in place rather than failing halfway.
    vi.mocked(backend.previewRollback).mockResolvedValue({
      restore: ["one.ts", "held.txt"],
      remove: ["alias"],
      changed_since: [],
    });
    vi.mocked(backend.rollbackTurn).mockResolvedValue({
      status: "rolled_back",
      run_id: "run-1",
      restored: 1,
      removed: ["alias"],
      skipped: ["held.txt"],
    });
    show(snapshotted());

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));
    // Opens once the preview is back; until then the page's own button matches too.
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /Roll back turn/ }));

    expect(
      await screen.findByText(
        "Rolled back: 1 file restored, 1 removed, 1 left unchanged (behind a link, or open in another program).",
      ),
    ).toBeInTheDocument();
  });

  it("undoes a roll back, and leaves alone what was reverted by itself", async () => {
    vi.mocked(backend.previewRollback).mockResolvedValue({
      restore: ["one.ts"],
      remove: [],
      changed_since: [],
    });
    vi.mocked(backend.rollbackTurn).mockResolvedValue({
      status: "rolled_back",
      run_id: "run-1",
      restored: 1,
      removed: [],
      undo_commit: "def5678",
    });
    vi.mocked(backend.previewUndoRollback).mockResolvedValue({
      restore: ["one.ts"],
      remove: ["back.ts"],
      changed_since: [],
      left_out: [".env"],
    });
    vi.mocked(backend.undoRollback).mockResolvedValue({
      status: "rollback_undone",
      run_id: "run-1",
      restored: 1,
      removed: ["back.ts"],
      skipped: [],
      left_out: [".env"],
    });
    show([...snapshotted(), checkpoint("b", "two.ts", "run-1", 2, true)]);

    fireEvent.click(screen.getByRole("button", { name: /Roll back turn/ }));
    let dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /Roll back turn/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo roll back" }));

    dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Removed: back.ts.");
    expect(dialog).toHaveTextContent(
      "Kept as they are, because the snapshot does not hold them: .env.",
    );
    expect(backend.undoRollback).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo roll back" }));

    expect(await screen.findByRole("button", { name: "Roll back turn" })).toBeEnabled();
    const [one, , two] = useSession.getState().artifacts;
    expect(one.metadata.reverted).toBeFalsy();
    expect(two.metadata.reverted).toBe(true);
  });

  it("offers it for a turn rolled back before the session was opened", () => {
    const [file, turn] = snapshotted();
    show([file, { ...turn, metadata: { ...turn.metadata, rolled_back_at: 5, undo_commit: "d" } }]);

    expect(screen.getByRole("button", { name: "Undo roll back" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /Roll back turn/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reverted" })).toBeDisabled();
  });

  it("still reverts a single file on its own", async () => {
    show([checkpoint("only", "one.ts", "run-1", 1)]);

    fireEvent.click(screen.getByRole("button", { name: "Revert file" }));
    // The confirmation uses the same verb as the button that opened it.
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Revert one.ts to how it was before this change?");
    fireEvent.click(within(dialog).getByRole("button", { name: "Revert file" }));

    await waitFor(() => expect(backend.revertCheckpoint).toHaveBeenCalledWith("s1", "only"));
  });
});
