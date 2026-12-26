import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { RunRecord } from "../api/types";
import { useRuns } from "../store/runs";
import { useSession } from "../store/session";
import { InterruptedRunBanner } from "./InterruptedRunBanner";

const cut = {
  id: "r1",
  session_id: "s1",
  status: "failed",
  error_code: "backend_restarted",
  started_at: 5,
} as RunRecord;

describe("InterruptedRunBanner", () => {
  const sendPrompt = vi.fn(async () => true);

  beforeEach(() => {
    sendPrompt.mockReset().mockResolvedValue(true);
    useRuns.setState({ runs: [cut] });
    useSession.setState({
      sessionId: "s1",
      mode: "coding",
      busy: false,
      connected: true,
      sendPrompt,
    });
  });

  it("asks the agent to carry on, and goes once that was sent", async () => {
    render(<InterruptedRunBanner />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    });

    expect(sendPrompt).toHaveBeenCalledWith(expect.stringContaining("Continue that task"));
    expect(screen.queryByText("The last run was interrupted")).not.toBeInTheDocument();
  });

  it("stays when it could not be sent, instead of taking the offer away", async () => {
    sendPrompt.mockResolvedValue(false);
    render(<InterruptedRunBanner />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    });

    expect(screen.getByText("The last run was interrupted")).toBeInTheDocument();
  });

  it("waits for the connection it needs", () => {
    useSession.setState({ connected: false });
    render(<InterruptedRunBanner />);
    expect(screen.getByRole("button", { name: "Resume" })).toBeDisabled();
  });

  it("leaves research to its own offer", () => {
    useSession.setState({ mode: "research" });
    render(<InterruptedRunBanner />);
    expect(screen.queryByText("The last run was interrupted")).not.toBeInTheDocument();
  });

  it("takes up interrupted research as research, in a task set to normal since", async () => {
    const setResearch = vi.fn(async () => true);
    const resumeResearch = vi.fn(() => true);
    useRuns.setState({ runs: [{ ...cut, snapshot: { mode: "research" } }] });
    useSession.setState({ mode: "work", setResearch, resumeResearch });
    render(<InterruptedRunBanner />);
    const press = () =>
      act(async () => {
        fireEvent.click(screen.getByRole("button", { name: "Resume" }));
      });
    await press();

    expect(setResearch).toHaveBeenCalledWith(true);
    expect(resumeResearch).toHaveBeenCalledExactlyOnceWith("r1");
    expect(sendPrompt).not.toHaveBeenCalled();

    // Research could not be turned on: nothing is resumed, and the offer stays.
    setResearch.mockResolvedValue(false);
    await press();
    expect(resumeResearch).toHaveBeenCalledTimes(1);
    expect(screen.getByText("The last run was interrupted")).toBeInTheDocument();
  });

  it("speaks only of the latest run", () => {
    useRuns.setState({ runs: [cut, { ...cut, id: "r2", error_code: null, started_at: 9 }] });
    render(<InterruptedRunBanner />);
    expect(screen.queryByText("The last run was interrupted")).not.toBeInTheDocument();
  });
});
