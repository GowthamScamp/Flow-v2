import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
import { ApprovalDialog } from "./ApprovalDialog";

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
    expect(answerApproval).toHaveBeenCalledWith(false);
  });
});
