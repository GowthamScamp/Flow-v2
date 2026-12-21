import { describe, expect, it } from "vitest";
import type { RunRecord } from "../api/types";
import { runState, taskStates } from "./runStatus";

function run(
  sessionId: string,
  status: RunRecord["status"],
  startedAt: number,
  extra: Partial<RunRecord> = {},
): RunRecord {
  return {
    id: `${sessionId}-${startedAt}`,
    session_id: sessionId,
    turn_id: `turn-${startedAt}`,
    status,
    started_at: startedAt,
    completed_at: null,
    outcome: null,
    error_code: null,
    usage: null,
    snapshot: null,
    ...extra,
  };
}

describe("runState", () => {
  it("names each backend state in the sidebar's words", () => {
    expect(runState(run("a", "awaiting_approval", 1))).toBe("needs-you");
    for (const status of ["queued", "running", "planning", "executing", "verifying"] as const) {
      expect(runState(run("a", status, 1))).toBe("working");
    }
    expect(runState(run("a", "completed", 1))).toBe("done");
    expect(runState(run("a", "failed", 1))).toBe("failed");
    expect(runState(run("a", "cancelled", 1))).toBe("stopped");
  });

  it("does not call a run a restart cut short a failure", () => {
    // The backend marks these failed, with its own reason, when it restarts.
    const cut = run("a", "failed", 1, { outcome: "interrupted", error_code: "backend_restarted" });

    expect(runState(cut)).toBe("interrupted");
  });
});

describe("taskStates", () => {
  it("says how the latest run ended", () => {
    const states = taskStates([run("a", "completed", 2), run("a", "failed", 1)]);

    expect(states.get("a")).toBe("done");
  });

  it("does not depend on the order the runs arrive in", () => {
    const states = taskStates([run("a", "failed", 1), run("a", "completed", 2)]);

    expect(states.get("a")).toBe("done");
  });

  it("needs you while any run waits on an approval, whatever came after", () => {
    const states = taskStates([run("a", "completed", 3), run("a", "awaiting_approval", 2)]);

    expect(states.get("a")).toBe("needs-you");
  });

  it("is working while any run is under way", () => {
    const states = taskStates([run("a", "failed", 3), run("a", "executing", 2)]);

    expect(states.get("a")).toBe("working");
  });

  it("keeps each task's state to itself", () => {
    const states = taskStates([run("a", "cancelled", 2), run("b", "awaiting_approval", 1)]);

    expect(states.get("a")).toBe("stopped");
    expect(states.get("b")).toBe("needs-you");
    expect(states.has("c")).toBe(false);
  });
});
