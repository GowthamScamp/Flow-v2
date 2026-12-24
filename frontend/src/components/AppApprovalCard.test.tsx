import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession, type PendingApproval } from "../store/session";
import { ApprovalDialog } from "./ApprovalDialog";
import { AppApprovalCard, grantOffers, isAppApproval, riskTagLabel } from "./AppApprovalCard";

vi.mock("../hooks/useAttachmentImage", () => ({
  useAttachmentImageUrl: (id: string | null) => (id ? `blob:flow/${id}` : null),
}));

function request(overrides: Partial<PendingApproval> = {}): PendingApproval {
  return {
    id: "approval-1",
    kind: "computer_use",
    summary: "Allow Flow to look at Notepad?",
    detail: "",
    proposedContent: null,
    targetApp: "Notepad",
    riskTags: [],
    offers: ["look_task", "look_always", "act_task", "act_always"],
    previewAttachmentId: null,
    source: null,
    ...overrides,
  };
}

describe("the words on an app approval", () => {
  it("reads each risk tag as plain words, including ones it does not know", () => {
    expect(riskTagLabel("sends_message")).toBe("Sends a message");
    expect(riskTagLabel("password_field")).toBe("Password field");
    expect(riskTagLabel("types_text")).toBe("Types text");
    expect(riskTagLabel("new_site")).toBe("New site");
    expect(riskTagLabel("sign_in")).toBe("Sign-in page");
    expect(riskTagLabel("submits_form")).toBe("Submits a form");
    expect(riskTagLabel("read_only_mode")).toBe("Read-only mode");
    expect(riskTagLabel("outside_grants")).toBe("Outside your folders");
    expect(riskTagLabel("sends_or_changes")).toBe("Sends or changes something");
    expect(grantOffers(["read_task", "edit_always", "write_task"])).toEqual([
      "read_task",
      "edit_always",
    ]);
  });

  it("keeps only well-formed grants and knows an app approval when it sees one", () => {
    expect(grantOffers(["look_task", "take_over", "act_forever", "act_always"])).toEqual([
      "look_task",
      "act_always",
    ]);
    expect(isAppApproval(request())).toBe(true);
    expect(
      isAppApproval(
        request({ targetApp: null, offers: [], riskTags: [], previewAttachmentId: null }),
      ),
    ).toBe(false);
  });
});

describe("AppApprovalCard: using an app", () => {
  it("starts at Look, for this task, and grants exactly that", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={request()} onAnswer={onAnswer} />);

    expect(screen.getByRole("radio", { name: /^Look See its window/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^This task/ })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Allow looking for this task" }));

    expect(onAnswer).toHaveBeenCalledWith(true, { grant: "look_task" });
  });

  it("grants looking and acting, always, when chosen", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={request()} onAnswer={onAnswer} />);

    fireEvent.click(screen.getByRole("radio", { name: /^Look and act/ }));
    fireEvent.click(screen.getByRole("radio", { name: /^Always/ }));
    fireEvent.click(screen.getByRole("button", { name: "Allow looking and acting, always" }));

    expect(onAnswer).toHaveBeenCalledWith(true, { grant: "act_always" });
  });

  it("offers only what the request offers", () => {
    render(
      <AppApprovalCard
        approval={request({
          summary: "Allow Flow to use Notepad for this task?",
          offers: ["act_task"],
        })}
        onAnswer={vi.fn()}
      />,
    );

    expect(screen.queryByRole("radio", { name: /^Look See/ })).toBeNull();
    expect(screen.getByRole("radio", { name: /^Look and act/ })).toBeChecked();
    expect(screen.queryByRole("radio", { name: /^Always/ })).toBeNull();
  });

  it("sends the note with Enter, as the other request card does", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={request()} onAnswer={onAnswer} />);
    const note = screen.getByLabelText(/If you say no/);
    fireEvent.keyDown(note, { key: "Enter" });
    expect(onAnswer).not.toHaveBeenCalled();
    fireEvent.change(note, { target: { value: "use the File menu" } });
    fireEvent.keyDown(note, { key: "Enter" });
    expect(onAnswer).toHaveBeenCalledWith(false, { message: "use the File menu" });
  });

  it("says no with an optional note, and Alt+D and Alt+A answer from the keyboard", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={request()} onAnswer={onAnswer} />);

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "use the menu" } });
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(onAnswer).toHaveBeenLastCalledWith(false, { message: "use the menu" });

    fireEvent.keyDown(screen.getByRole("button", { name: "Deny" }), { key: "a", altKey: true });
    expect(onAnswer).toHaveBeenLastCalledWith(true, { grant: "look_task" });
    fireEvent.keyDown(screen.getByRole("button", { name: "Deny" }), { key: "d", altKey: true });
    expect(onAnswer).toHaveBeenLastCalledWith(false, { message: "use the menu" });
  });
});

describe("AppApprovalCard: a folder", () => {
  const folder = request({
    kind: "folder_grant",
    summary: "Use the folder Downloads?",
    targetApp: null,
    detail: "C:\\Users\\me\\Downloads",
    offers: ["read_task", "read_always", "edit_task", "edit_always"],
  });

  it("offers Read or Read and edit, and says what Allow grants", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={folder} onAnswer={onAnswer} />);

    expect(screen.getByText(/Needs you/)).toHaveTextContent("Needs you · A folder");
    expect(screen.getByRole("group", { name: "What Flow may do with this folder" })).toBeVisible();
    fireEvent.click(
      screen.getByRole("button", { name: "Allow reading this folder for this task" }),
    );
    expect(onAnswer).toHaveBeenLastCalledWith(true, { grant: "read_task" });

    fireEvent.click(screen.getByRole("radio", { name: /^Read and edit/ }));
    fireEvent.click(screen.getByRole("radio", { name: /^Always/ }));
    fireEvent.click(
      screen.getByRole("button", { name: "Allow reading and editing this folder, always" }),
    );
    expect(onAnswer).toHaveBeenLastCalledWith(true, { grant: "edit_always" });
  });
});

describe("AppApprovalCard: one action", () => {
  const action = request({
    kind: "computer_action",
    summary: "Click Send in Outlook",
    targetApp: "Outlook",
    riskTags: ["consequential_control", "sends_message"],
    offers: ["take_over"],
    previewAttachmentId: "crop1",
    source: "email from a@b.com",
  });

  it("shows why it asks, where the idea came from, and what it will click", () => {
    render(<AppApprovalCard approval={action} onAnswer={vi.fn()} />);

    const tags = screen.getByRole("list", { name: "Why Flow asks" });
    expect(tags).toHaveTextContent("May not be undoable");
    expect(tags).toHaveTextContent("Sends a message");
    expect(screen.getByText(/Suggested by:/).parentElement).toHaveTextContent(
      "Suggested by: email from a@b.com",
    );
    expect(screen.getByAltText("What Flow will act on in Outlook")).toHaveAttribute(
      "src",
      "blob:flow/crop1",
    );
    // No grant is on offer, so there is nothing to choose.
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("opens the preview full size", () => {
    render(<AppApprovalCard approval={action} onAnswer={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Open What Flow will act on in Outlook" }));
    expect(screen.getByRole("dialog", { name: /what Flow will act on in Outlook/ })).toBeVisible();
  });

  it("allows it once, or hands the step to you with Take over", () => {
    const onAnswer = vi.fn();
    render(<AppApprovalCard approval={action} onAnswer={onAnswer} />);

    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    expect(onAnswer).toHaveBeenLastCalledWith(true, {});
    fireEvent.click(screen.getByRole("button", { name: "Take over" }));
    expect(onAnswer).toHaveBeenLastCalledWith(false, { takeOver: true });
  });

  it("never offers Allow for a password field: only Take over or skip", () => {
    const onAnswer = vi.fn();
    render(
      <AppApprovalCard
        approval={request({
          summary: "Type into the password field in Edge",
          targetApp: "Edge",
          riskTags: ["password_field", "types_text"],
          offers: ["take_over"],
        })}
        onAnswer={onAnswer}
      />,
    );

    expect(screen.getByText(/Flow never does this itself/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Allow/ })).toBeNull();
    fireEvent.keyDown(screen.getByRole("button", { name: "Skip this step" }), {
      key: "a",
      altKey: true,
    });
    expect(onAnswer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Take over" }));
    expect(onAnswer).toHaveBeenCalledWith(false, { takeOver: true });
  });
});

describe("ApprovalDialog with an app approval", () => {
  const answerApproval = vi.fn();

  beforeEach(() => {
    answerApproval.mockReset();
    useSession.setState({ approval: request(), answerApproval, autoApproveWeb: true });
  });

  it("shows the app card, focuses Deny first, and sends the grant", async () => {
    render(<ApprovalDialog />);

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAccessibleName("Allow Flow to look at Notepad?");
    await waitFor(() => expect(screen.getByRole("button", { name: "Deny" })).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Allow looking for this task" }));

    expect(answerApproval).toHaveBeenCalledWith(true, undefined, undefined, {
      grant: "look_task",
      message: undefined,
      takeOver: undefined,
    });
  });

  it("is never answered by Allow web access this turn", () => {
    // A browser action may be "external_apis"; the turn's web allowance must
    // not click it through unseen.
    useSession.setState({ approval: request({ kind: "external_apis" }) });
    render(<ApprovalDialog />);
    expect(answerApproval).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeVisible();
  });
});
