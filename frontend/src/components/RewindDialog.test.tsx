import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { useSession } from "../store/session";
import { RewindDialog } from "./RewindDialog";

describe("RewindDialog", () => {
  const rewind = vi.fn();
  const onClose = vi.fn();

  beforeEach(() => {
    rewind.mockReset().mockReturnValue(true);
    onClose.mockReset();
    useSession.setState({ sessionId: "s1", rewind });
  });

  it("offers files and conversation separately when files would change", async () => {
    vi.spyOn(backend, "previewRewind").mockResolvedValue({
      restore: ["a.py"],
      remove: ["b.py"],
      changed_since: ["mine.py"],
    });
    render(<RewindDialog seq={4} onClose={onClose} />);

    fireEvent.click(await screen.findByRole("button", { name: "Code and conversation" }));
    expect(rewind).toHaveBeenLastCalledWith(4, { code: true, conversation: true });
    expect(onClose).toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("lost if you roll back: mine.py");

    fireEvent.click(screen.getByRole("button", { name: "Code only" }));
    expect(rewind).toHaveBeenLastCalledWith(4, { code: true, conversation: false });
    fireEvent.click(screen.getByRole("button", { name: "Conversation only" }));
    expect(rewind).toHaveBeenLastCalledWith(4, { code: false, conversation: true });
  });

  it("offers only the conversation when no file has changed", async () => {
    vi.spyOn(backend, "previewRewind").mockResolvedValue({
      restore: [],
      remove: [],
      changed_since: [],
    });
    render(<RewindDialog seq={2} onClose={onClose} />);

    expect(await screen.findByText(/No file has changed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Code only" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Code and conversation" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Conversation only" })).toBeEnabled();
  });

  it("starts on Cancel and stays open if the message could not be sent", async () => {
    vi.spyOn(backend, "previewRewind").mockResolvedValue({
      restore: [],
      remove: [],
      changed_since: [],
    });
    rewind.mockReturnValue(false);
    render(<RewindDialog seq={2} onClose={onClose} />);

    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "Conversation only" }));
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Could not reach the server");
  });
});
