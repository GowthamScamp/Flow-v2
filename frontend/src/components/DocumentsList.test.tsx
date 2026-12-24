import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSession, type TimelineItem } from "../store/session";
import { DocumentsList, documentsOf } from "./DocumentsList";

let count = 0;
function step(name: string, path: string, result: string, status = "ok"): TimelineItem {
  count += 1;
  return {
    kind: "tool",
    id: `t${count}`,
    toolCallId: `c${count}`,
    name,
    args: { path },
    status,
    result,
  } as TimelineItem;
}

const home = "C:\\Users\\me\\Documents";

describe("documentsOf", () => {
  it("lists what finished steps wrote, the newest first and each file once", () => {
    const made = documentsOf([
      step("office_write", "plan.docx", `Made ${home}\\plan.docx (Word document, 9,120 bytes).`),
      step("office_write", "sums.xlsx", `Made ${home}\\sums.xlsx (Excel workbook, 5,000 bytes).`),
      step("office_read", "old.docx", `Word document ${home}\\old.docx (3 lines).`),
      step("office_write", "no.docx", "ERROR: The user did not allow it.", "error"),
      step("office_write", "soon.docx", "", "running"),
      step("office_edit", "plan.docx", `Changed ${home}\\Plan.docx: added 2 lines.`),
    ]);

    expect(made).toEqual([
      { path: `${home}\\Plan.docx`, name: "Plan.docx", folder: home },
      { path: `${home}\\sums.xlsx`, name: "sums.xlsx", folder: home },
    ]);
  });

  it("reads a name with brackets, a note after it, and a path with slashes", () => {
    const made = documentsOf([
      step(
        "office_write",
        "a.docx",
        "Replaced /home/me/notes (v2).docx (1).docx (Word document, 12 bytes). The version before is kept for 30 days: /tmp/x.docx",
      ),
    ]);
    expect(made).toEqual([
      {
        path: "/home/me/notes (v2).docx (1).docx",
        name: "notes (v2).docx (1).docx",
        folder: "/home/me",
      },
    ]);
  });

  it("falls back to the path that was asked for", () => {
    expect(documentsOf([step("office_write", "plan.docx", "Done.")])).toEqual([
      { path: "plan.docx", name: "plan.docx", folder: "" },
    ]);
  });
});

describe("DocumentsList", () => {
  const writeText = vi.fn<(text: string) => Promise<void>>();

  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    useSession.setState({
      timeline: [
        step("office_write", "plan.docx", `Made ${home}\\plan.docx (Word document, 1 bytes).`),
      ],
    });
  });

  it("names the file and its folder, and copies the whole path", async () => {
    render(<DocumentsList />);
    expect(screen.getByText("plan.docx")).toBeInTheDocument();
    expect(screen.getByText(home)).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy the path of plan.docx" }));
    });

    expect(writeText).toHaveBeenCalledWith(`${home}\\plan.docx`);
    expect(screen.getByRole("status")).toHaveTextContent("Path copied.");
  });

  it("says when the clipboard refused it", async () => {
    writeText.mockRejectedValue(new Error("denied"));
    render(<DocumentsList />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy the path of plan.docx" }));
    });
    expect(screen.getByRole("status")).toHaveTextContent("could not be copied");
  });
});
