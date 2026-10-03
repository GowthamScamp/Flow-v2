import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import { useApp } from "../../store/app";
import { AuditSection, describeAuditEntry } from "./AuditSection";

vi.mock("../../api/client", () => ({ backend: { audit: vi.fn() } }));

/**
 * The log used to list only each record's event name and time: a column of
 * "tool_call" rows that could not say what the agent had done.
 */
describe("AuditSection", () => {
  beforeEach(() => {
    useApp.setState({
      bootstrap: { sessions: [{ id: "s1", title: "Fix the bank bug" }] } as never,
    });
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
    expect(screen.getAllByText(/Fix the bank bug/)).toHaveLength(3);
  });
});

describe("describeAuditEntry", () => {
  it("names a web request by what it asked for", () => {
    expect(
      describeAuditEntry({ event: "tool_call", tool: "web_search", args: { query: "mona lisa" } }),
    ).toBe("web_search · mona lisa");
  });

  it("tells a stopped turn from a finished one", () => {
    expect(describeAuditEntry({ event: "turn_end", stopped: true })).toBe("Turn stopped");
    expect(describeAuditEntry({ event: "turn_end", stopped: false })).toBe("Turn finished");
  });
});
