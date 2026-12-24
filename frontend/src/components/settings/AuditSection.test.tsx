import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import { AuditSection, describeAuditEntry } from "./AuditSection";

vi.mock("../../api/client", () => ({ backend: { audit: vi.fn(), sessions: vi.fn() } }));

/**
 * The log used to list only each record's event name and time: a column of
 * "tool_call" rows that could not say what the agent had done.
 */
describe("AuditSection", () => {
  beforeEach(() => {
    // Asked for here: the start-up snapshot holds only the newest 50 names.
    vi.mocked(backend.sessions).mockResolvedValue([
      { id: "s1", title: "Fix the bank bug" },
    ] as never);
    vi.mocked(backend.audit).mockResolvedValue({
      entries: [
        {
          ts: 1_700_000_002,
          event: "tool_result",
          session_id: "s1",
          tool: "edit_file",
          ok: false,
          summary: "old_string not found",
        },
        {
          ts: 1_700_000_001,
          event: "approval",
          session_id: "s1",
          summary: "edit bank.py",
          approved: false,
          edited: false,
        },
        {
          ts: 1_700_000_000,
          event: "tool_call",
          session_id: "s1",
          tool: "read_file",
          args: { file_path: "bank.py" },
        },
      ],
    });
  });

  it("says what each record was, how it ended, and in which conversation", async () => {
    render(<AuditSection />);

    expect(await screen.findByText("read_file · bank.py")).toBeInTheDocument();
    expect(screen.getByText("edit bank.py")).toBeInTheDocument();
    expect(screen.getByText("rejected")).toBeInTheDocument();
    expect(screen.getByText("failed")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText(/Fix the bank bug/)).toHaveLength(3));
  });

  it("finds the actions of a task by its name", async () => {
    vi.mocked(backend.sessions).mockResolvedValue([
      { id: "s1", title: "Fix the bank bug" },
      { id: "s2", title: "Holiday plan" },
    ] as never);
    vi.mocked(backend.audit).mockResolvedValue({
      entries: [
        { ts: 2, event: "tool_call", session_id: "s1", tool: "git", args: { action: "status" } },
        { ts: 1, event: "tool_call", session_id: "s2", tool: "web_search", args: { query: "sun" } },
      ],
    });
    render(<AuditSection />);
    await screen.findByText(/Holiday plan/);

    fireEvent.change(screen.getByLabelText("Filter audited actions"), {
      target: { value: "holiday" },
    });

    expect(screen.getByText("web_search · sun")).toBeInTheDocument();
    expect(screen.queryByText("git · status")).not.toBeInTheDocument();
  });

  it("offers to try again when the log cannot be read, instead of calling it empty", async () => {
    vi.mocked(backend.audit).mockRejectedValueOnce(new Error("The log is locked."));
    render(<AuditSection />);

    expect(await screen.findByText("The log is locked.")).toBeInTheDocument();
    expect(screen.queryByText("No audited actions yet.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("read_file · bank.py")).toBeInTheDocument();
  });
});

describe("describeAuditEntry", () => {
  it("names a web request by what it asked for", () => {
    expect(
      describeAuditEntry({ event: "tool_call", tool: "web_search", args: { query: "mona lisa" } }),
    ).toBe("web_search · mona lisa");
  });

  it("names the mode a turn ran in as the app does", () => {
    expect(describeAuditEntry({ event: "turn_start", mode: "coding" })).toBe("Turn started · Code");
    expect(describeAuditEntry({ event: "turn_start", mode: "chat" })).toBe("Turn started · Work");
  });

  it("tells a stopped turn from a finished one", () => {
    expect(describeAuditEntry({ event: "turn_end", stopped: true })).toBe("Turn stopped");
    expect(describeAuditEntry({ event: "turn_end", stopped: false })).toBe("Turn finished");
  });
});
