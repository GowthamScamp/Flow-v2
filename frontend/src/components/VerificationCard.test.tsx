import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { useSession, type VerificationItem } from "../store/session";
import { VerificationCard } from "./VerificationCard";

function round(number: number, status: VerificationItem["status"]): VerificationItem {
  return {
    kind: "verification",
    id: `v${number}`,
    round: number,
    status,
    checks: [{ name: "tests", command: "npm test", ok: status !== "failed", exit_code: 1 }],
  };
}

describe("VerificationCard", () => {
  beforeEach(() => useSession.setState({ busy: true, timeline: [] }));

  it("claims a fix is under way only while the run goes on", () => {
    const failed = round(3, "failed");
    useSession.setState({ timeline: [failed] });
    render(<VerificationCard item={failed} />);
    expect(screen.getByText("Some checks failed; the agent is fixing them")).toBeInTheDocument();

    // The last round failed and the run ended: nobody is fixing anything.
    act(() => useSession.setState({ busy: false }));
    expect(screen.getByText("Some checks still fail")).toBeInTheDocument();
  });

  it("says an earlier round was worked on once the checks ran again", () => {
    const failed = round(1, "failed");
    useSession.setState({ timeline: [failed, round(2, "running")] });
    render(<VerificationCard item={failed} />);
    expect(screen.getByText("Some checks failed; the agent worked on them")).toBeInTheDocument();
    expect(screen.getByText("failed (exit code 1)")).toBeInTheDocument();
  });
});
