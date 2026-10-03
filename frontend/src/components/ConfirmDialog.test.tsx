import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConfirmProvider, useConfirm, type ConfirmRequest } from "./ConfirmDialog";

/** Fires a confirm on click and records what it resolved to. */
function Harness({
  request,
  answers,
}: {
  request: ConfirmRequest;
  answers: (boolean | "pending")[];
}) {
  const confirm = useConfirm();
  return (
    <button
      onClick={() => {
        void confirm(request).then((answer) => answers.push(answer));
      }}
    >
      ask
    </button>
  );
}

function ask(request: ConfirmRequest) {
  const answers: (boolean | "pending")[] = [];
  render(
    <ConfirmProvider>
      <Harness request={request} answers={answers} />
    </ConfirmProvider>,
  );
  fireEvent.click(screen.getByText("ask"));
  return answers;
}

const destructive: ConfirmRequest = {
  title: "Delete “Evidence review”?",
  body: "Its stored messages cannot be recovered.",
  confirmLabel: "Delete",
  tone: "danger",
};

describe("ConfirmDialog", () => {
  it("resolves true when the confirming action is chosen", async () => {
    const answers = ask(destructive);

    expect(screen.getByText("Delete “Evidence review”?")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    });

    expect(answers).toEqual([true]);
  });

  it("resolves false when cancelled", async () => {
    const answers = ask(destructive);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    });

    expect(answers).toEqual([false]);
  });

  it("resolves false on Escape, so dismissing never means yes", async () => {
    const answers = ask(destructive);

    await act(async () => {
      fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    });

    expect(answers).toEqual([false]);
  });

  it("puts initial focus on the safe choice", () => {
    ask(destructive);

    // Enter on a dialog the user has not read must not confirm a deletion.
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("announces itself as an alertdialog", () => {
    ask(destructive);

    // `alertdialog`, not `dialog` — it interrupts to ask a question. The
    // workbench shortcut guard keys off this role too.
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveAttribute("data-state", "open");
    expect(dialog).toHaveAccessibleDescription("Its stored messages cannot be recovered.");
  });
});

describe("native dialogs", () => {
  function sourceFiles(dir: string): string[] {
    return readdirSync(dir).flatMap((entry) => {
      const path = join(dir, entry);
      if (statSync(path).isDirectory()) return sourceFiles(path);
      return /\.(tsx?|css)$/.test(entry) ? [path] : [];
    });
  }

  it("are not used anywhere in the product", () => {
    // `window.confirm` in a packaged Electron app draws an unstyled OS dialog
    // over a themed interface and blocks the renderer while it is up. Matching
    // on the opening paren so the prose above, which names it, does not trip.
    const offenders = sourceFiles(join(process.cwd(), "src")).filter((path) =>
      /window\.(confirm|alert|prompt)\(/.test(readFileSync(path, "utf8")),
    );

    expect(offenders).toEqual([]);
  });
});
