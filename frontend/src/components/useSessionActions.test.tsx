import { act, renderHook, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { SessionSummary } from "../api/types";
import { useComposer } from "../store/composer";
import { useFollowups } from "../store/followups";
import { useSession } from "../store/session";
import { useTaskLists } from "../store/taskLists";
import { toast, useToasts } from "../store/toasts";
import { ConfirmProvider } from "./ConfirmDialog";
import { useSessionActions } from "./useSessionActions";

vi.mock("../api/client", () => ({
  backend: {
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => undefined),
    restoreSession: vi.fn(async () => undefined),
  },
  authToken: vi.fn(async () => null),
}));

const task = (id: string) =>
  ({ id, title: `Task ${id}`, mode: "work" }) as unknown as SessionSummary;

function actions() {
  return renderHook(() => useSessionActions(vi.fn()), { wrapper: ConfirmProvider }).result;
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  useToasts.setState({ toasts: [] });
  useTaskLists.setState({ lastDeleteAt: null });
  useFollowups.setState({ queues: {}, paused: {} });
  useComposer.setState({ context: "draft:work", draft: "", files: {}, setAside: null });
  useSession.setState({ sessionId: "a", sessionTitle: "Task a" });
});

describe("renaming", () => {
  it("renames the open task in the top bar too, and only that one", async () => {
    const hook = actions();
    await act(async () => void (await hook.current.rename(task("b"), "Other")));
    expect(useSession.getState().sessionTitle).toBe("Task a");

    await act(async () => void (await hook.current.rename(task("a"), "  Trip to Oslo ")));
    expect(backend.updateSession).toHaveBeenLastCalledWith("a", { title: "Trip to Oslo" });
    expect(useSession.getState().sessionTitle).toBe("Trip to Oslo");
  });

  it("lets the field close on an unchanged name, and saves nothing", async () => {
    const hook = actions();
    let done = false;
    await act(async () => {
      done = await hook.current.rename(task("a"), "Task a");
    });
    expect(done).toBe(true);
    expect(backend.updateSession).not.toHaveBeenCalled();
  });
});

describe("what was typed in a deleted task", () => {
  const file = { id: "f1", filename: "notes.md", kind: "text", byte_size: 5 } as never;
  const kept = () => Object.keys(localStorage).filter((key) => key.startsWith("flow:"));

  function typeInto(id: string) {
    useComposer.setState({ context: `session:${id}` });
    useComposer.getState().setDraft("half a sentence");
    useComposer.getState().setFiles(`session:${id}`, [file]);
    useFollowups.getState().enqueue(id, "then this");
    useFollowups.getState().enqueue(id, "then that");
  }

  it("leaves this computer with it, and comes back with an Undo", async () => {
    typeInto("a");
    expect(kept()).toHaveLength(2);
    const hook = actions();

    await act(async () => void (await hook.current.remove(task("a"))));

    expect(kept()).toEqual([]);
    expect(useComposer.getState()).toMatchObject({ draft: "", files: {} });
    const [undo] = useToasts.getState().toasts;
    expect(undo).toMatchObject({
      timeoutMs: 60_000,
      message: "You can undo this here for a minute.",
    });

    act(() => undo.action?.run());
    await waitFor(() => expect(useComposer.getState().draft).toBe("half a sentence"));
    expect(backend.restoreSession).toHaveBeenCalledWith("a");
    expect(useComposer.getState().files["session:a"]).toEqual([file]);
    expect(useFollowups.getState().queues.a.map((item) => item.text)).toEqual([
      "then this",
      "then that",
    ]);
  });

  it("can come back for its whole minute, however many other messages arrive", async () => {
    // The seventh pushed it out, and there is no other way back.
    typeInto("a");
    const hook = actions();
    for (const id of ["a", "b", "c", "d", "e", "f", "g"]) {
      // One after another, each well after the last.
      useTaskLists.setState({ lastDeleteAt: null });
      await act(async () => void (await hook.current.remove(task(id))));
    }
    for (let index = 0; index < 8; index += 1) toast({ level: "info", title: `News ${index}` });

    const { toasts } = useToasts.getState();
    const undos = toasts.filter((item) => item.action);
    expect(undos).toHaveLength(7);
    // What offers nothing still goes, the oldest first, but not unseen.
    expect(toasts.filter((item) => !item.action).map((item) => item.title)).toEqual(["News 7"]);
    act(() => undos[0].action?.run());
    await waitFor(() => expect(useComposer.getState().draft).toBe("half a sentence"));
    expect(backend.restoreSession).toHaveBeenCalledWith("a");
  });

  it("can be deleted again at once when the first try failed", async () => {
    const hook = actions();
    vi.mocked(backend.deleteSession).mockRejectedValueOnce(new Error("Busy."));
    await act(async () => void (await hook.current.remove(task("a"))));
    let gone = false;
    await act(async () => {
      gone = await hook.current.remove(task("a"));
    });
    expect(gone).toBe(true);
  });

  it("does not come back with an Undo that failed", async () => {
    typeInto("a");
    const hook = actions();
    await act(async () => void (await hook.current.remove(task("a"))));
    vi.mocked(backend.restoreSession).mockRejectedValueOnce(new Error("Gone."));

    act(() => useToasts.getState().toasts[0].action?.run());

    await waitFor(() => expect(hook.current.error).toContain("could not be restored"));
    expect(kept()).toEqual([]);
  });

  it("does not leave what an edit had set aside", async () => {
    useComposer.setState({
      context: "session:a",
      setAside: { context: "session:a", seq: 1, text: "typed before the edit", files: [] },
    });
    useComposer.getState().setDraft("the edit");
    const hook = actions();
    await act(async () => void (await hook.current.remove(task("a"))));

    expect(kept()).toEqual([]);
    expect(useComposer.getState().setAside).toBeNull();
    act(() => useToasts.getState().toasts[0].action?.run());
    await waitFor(() => expect(useComposer.getState().draft).toBe("typed before the edit"));
  });

  it("goes for every one of many, and the question promises a minute", async () => {
    typeInto("a");
    typeInto("b");
    const hook = actions();
    let deleting: Promise<number> = Promise.resolve(0);
    act(() => {
      deleting = hook.current.removeMany([task("a"), task("b")]);
    });
    expect(await screen.findByText(/You can undo this for a minute\./)).toBeInTheDocument();
    await act(async () => {
      screen.getByRole("button", { name: "Delete 2" }).click();
      await deleting;
    });

    expect(kept()).toEqual([]);
    expect(useToasts.getState().toasts).toHaveLength(1);
  });
});
