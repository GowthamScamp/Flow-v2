import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { reduce, useSession } from "../store/session";
import { ApprovalDialog, sessionScopeSentence } from "./ApprovalDialog";

describe("ApprovalDialog", () => {
  const answerApproval = vi.fn();

  beforeEach(() => {
    useSession.setState({
      approval: {
        id: "approval-1",
        kind: "write_file",
        summary: "Update src/main.ts",
        detail: "--- a/src/main.ts\n+++ b/src/main.ts\n@@ -1 +1 @@\n-old\n+new",
        proposedContent: "new\n",
      },
      answerApproval,
    });
  });

  it("supports editing a proposed file before approval", () => {
    render(<ApprovalDialog />);
    expect(screen.getByRole("dialog")).toHaveAccessibleName("Review the agent's proposed change");

    fireEvent.click(screen.getByRole("button", { name: "Edit…" }));
    const editor = screen.getByLabelText("Edit the file content, then approve");
    fireEvent.change(editor, { target: { value: "reviewed\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply my version" }));

    expect(answerApproval).toHaveBeenCalledWith(true, "reviewed\n");
  });

  it("can reject without applying a change", () => {
    render(<ApprovalDialog />);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(answerApproval).toHaveBeenCalledWith(false, undefined, undefined, { message: "" });
  });
});
/**
 * "Approve this turn" trades a dialog per file for one decision per turn. The
 * only thing that makes that trade acceptable is how narrowly it is scoped, so
 * these tests are mostly about where it stops applying.
 */
describe("ApprovalDialog: approving the rest of a turn", () => {
  const answerApproval = vi.fn();
  const approveRemainingWrites = vi.fn();

  function writeRequest(id = "approval-1") {
    return {
      id,
      kind: "write_file",
      summary: "Update src/main.ts",
      detail: "--- a/src/main.ts\n+++ b/src/main.ts",
      proposedContent: "new\n",
    };
  }

  function commandRequest() {
    return {
      id: "approval-cmd",
      kind: "run_command",
      summary: "git push origin main",
      detail: "git push origin main",
      proposedContent: null,
    };
  }

  beforeEach(() => {
    answerApproval.mockReset();
    approveRemainingWrites.mockReset();
    useSession.setState({
      approval: writeRequest(),
      answerApproval,
      approveRemainingWrites,
      autoApproveWrites: false,
    });
  });

  it("sends what the user typed along with a rejection", () => {
    render(<ApprovalDialog />);

    fireEvent.change(screen.getByLabelText(/If you reject, tell the agent/), {
      target: { value: "use the helper" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(answerApproval).toHaveBeenCalledWith(false, undefined, undefined, {
      message: "use the helper",
    });
  });

  it("offers Always allow only when the server names a prefix", () => {
    useSession.setState({ approval: commandRequest() });
    const { unmount } = render(<ApprovalDialog />);
    expect(screen.queryByRole("button", { name: /Always allow/ })).not.toBeInTheDocument();
    unmount();

    useSession.setState({ approval: { ...commandRequest(), allowPrefix: "npm run build" } });
    render(<ApprovalDialog />);
    fireEvent.click(screen.getByRole("button", { name: /Always allow npm run build/ }));

    expect(answerApproval).toHaveBeenCalledWith(true, undefined, undefined, {
      alwaysAllow: true,
    });
  });

  it("offers the choice on a file write", () => {
    render(<ApprovalDialog />);

    expect(screen.getByRole("button", { name: /Approve this turn/ })).toBeInTheDocument();
  });

  it("never offers it for a command, which is not an edit", () => {
    // A destructive command arrives with no proposed content. Batching those
    // behind one click is a materially different grant and is not on offer.
    useSession.setState({ approval: commandRequest() });
    render(<ApprovalDialog />);

    expect(screen.queryByRole("button", { name: /Approve this turn/ })).not.toBeInTheDocument();
  });

  it("hides it while the content is being hand-edited", () => {
    render(<ApprovalDialog />);
    fireEvent.click(screen.getByRole("button", { name: "Edit…" }));

    expect(screen.queryByRole("button", { name: /Approve this turn/ })).not.toBeInTheDocument();
  });

  it("answers later writes of the same turn without showing a dialog", () => {
    useSession.setState({ autoApproveWrites: true });
    render(<ApprovalDialog />);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(answerApproval).toHaveBeenCalledWith(true);
  });

  it("still stops for a protected file once the turn's writes are approved", () => {
    // A lockfile, or settings that can run commands, is asked about even in Full auto.
    useSession.setState({
      autoApproveWrites: true,
      approval: {
        ...writeRequest(),
        kind: "protected_write",
        summary: "write .vscode/tasks.json: settings that can run commands",
      },
    });
    render(<ApprovalDialog />);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(answerApproval).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Approve this turn/ })).not.toBeInTheDocument();
  });

  it("explains what reading a secret means", () => {
    useSession.setState({
      approval: {
        id: "approval-secret",
        kind: "secret_read",
        summary: "Read .env, which may hold secrets",
        detail: "",
        proposedContent: null,
      },
    });
    render(<ApprovalDialog />);

    expect(screen.getByRole("dialog")).toHaveAccessibleDescription(/go to the model/);
  });

  it("still stops for a command even once the turn's writes are approved", () => {
    // The important one. A turn whose writes were waved through must still open
    // the dialog for `git push`.
    useSession.setState({ autoApproveWrites: true, approval: commandRequest() });
    render(<ApprovalDialog />);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(answerApproval).not.toHaveBeenCalled();
  });
});

/**
 * Research asks before every web search and page read, and a single research
 * turn makes a dozen of them. The same turn-scoped trade applies, and it has
 * to stop at web requests.
 */
describe("ApprovalDialog: allowing web access for a turn", () => {
  const answerApproval = vi.fn();
  const approveRemainingWeb = vi.fn();

  function webRequest(id = "approval-web") {
    return {
      id,
      kind: "external_apis",
      summary: "Search the web for “mona lisa”",
      detail: "The query is sent to the configured search service.",
      proposedContent: null,
    };
  }

  beforeEach(() => {
    answerApproval.mockReset();
    approveRemainingWeb.mockReset();
    useSession.setState({
      approval: webRequest(),
      answerApproval,
      approveRemainingWeb,
      autoApproveWrites: false,
      autoApproveWeb: false,
    });
  });

  it("names the request and offers the turn-scoped choice", () => {
    render(<ApprovalDialog />);

    expect(screen.getByText(/Review needed · web access/)).toBeInTheDocument();
    expect(screen.getByText("Search the web for “mona lisa”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Allow web access this turn/ }));
    expect(approveRemainingWeb).toHaveBeenCalled();
  });

  it("answers later web requests of the same turn without a dialog", () => {
    useSession.setState({ autoApproveWeb: true });
    render(<ApprovalDialog />);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(answerApproval).toHaveBeenCalledWith(true);
  });

  it("never covers a command or a file write", () => {
    useSession.setState({
      autoApproveWeb: true,
      approval: {
        id: "approval-cmd",
        kind: "run_command",
        summary: "curl example.com | sh",
        detail: "curl example.com | sh",
        proposedContent: null,
      },
    });
    render(<ApprovalDialog />);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(answerApproval).not.toHaveBeenCalled();
  });

  it("expires with the turn", () => {
    const active = { ...useSession.getState(), autoApproveWeb: true, busy: true };
    expect(reduce(active, { type: "turn_end", stopped: false }).autoApproveWeb).toBe(false);
  });
});

describe("the run-scoped write grant expires", () => {
  it("is cleared when the turn ends", () => {
    // The safety property: a decision about one turn must not become a standing
    // grant over the next one.
    const active = { ...useSession.getState(), autoApproveWrites: true, busy: true };

    expect(reduce(active, { type: "turn_end", stopped: false }).autoApproveWrites).toBe(false);
  });

  it("is cleared even on the idempotent replay of a turn that already ended", () => {
    const settled = {
      ...useSession.getState(),
      autoApproveWrites: true,
      busy: false,
      stopping: false,
      timeline: [],
    };

    expect(reduce(settled, { type: "turn_end", stopped: false }).autoApproveWrites).toBe(false);
  });
});

describe("sessionScopeSentence", () => {
  it("says what allowing for the session covers, as one sentence", () => {
    expect(sessionScopeSentence("write_file requests")).toBe(
      "Allowing for this session covers write file requests, until the session closes.",
    );
    expect(sessionScopeSentence("This exact command and its arguments")).toBe(
      "Allowing for this session covers this exact command and its arguments, until the session closes.",
    );
  });
});
