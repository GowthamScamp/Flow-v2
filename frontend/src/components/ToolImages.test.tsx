import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ToolCard } from "../store/session";
import { ToolCallCard } from "./ToolCallCard";
import { screenshotAlt, ToolImageStrip } from "./ToolImages";

vi.mock("../hooks/useAttachmentImage", () => ({
  useAttachmentImageUrl: (id: string | null) => (id ? `blob:flow/${id}` : null),
}));
vi.mock("../api/client", () => ({ backend: { toolOutput: vi.fn() } }));

function card(overrides: Partial<ToolCard> = {}): ToolCard {
  return {
    kind: "tool",
    id: "t1",
    toolCallId: "call-1",
    name: "screenshot",
    args: {},
    status: "ok",
    result: "Took a screenshot of Notepad.",
    ...overrides,
  };
}

describe("tool images", () => {
  it("says which screenshot it is, and of how many", () => {
    expect(screenshotAlt("Look at the screen", 0, 1)).toBe("Screenshot from Look at the screen");
    expect(screenshotAlt("Look at the screen", 1, 3)).toBe(
      "Screenshot 2 of 3 from Look at the screen",
    );
  });

  it("shows a call's screenshots as thumbnails, without opening the card", () => {
    render(<ToolCallCard card={card({ images: ["a1", "a2"] })} />);

    const group = screen.getByRole("group", { name: /^Screenshots from/ });
    const thumbs = group.querySelectorAll("img");
    expect(thumbs).toHaveLength(2);
    expect(thumbs[0]).toHaveAttribute("src", "blob:flow/a1");
    expect(thumbs[0].getAttribute("alt")).toMatch(/^Screenshot 1 of 2 from /);
  });

  it("shows no strip for a call without images", () => {
    render(<ToolCallCard card={card()} />);
    expect(screen.queryByRole("group", { name: /^Screenshots from/ })).toBeNull();
  });

  it("opens a thumbnail full size; Esc closes it and focus returns", async () => {
    render(<ToolImageStrip images={["a1"]} what="Look at the screen" />);
    const thumb = screen.getByRole("button", { name: "Open Screenshot from Look at the screen" });
    thumb.focus();

    fireEvent.click(thumb);
    const dialog = screen.getByRole("dialog", { name: "Screenshot from Look at the screen" });
    expect(dialog.querySelector("img")).toHaveAttribute("src", "blob:flow/a1");
    // Focus moves inside the lightbox (Radix traps it there).
    expect(dialog.contains(document.activeElement)).toBe(true);

    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(thumb).toHaveFocus());
  });

  it("steps through several images with the arrow keys", () => {
    render(<ToolImageStrip images={["a1", "a2"]} what="Look at the screen" />);
    fireEvent.click(screen.getByRole("button", { name: /Open Screenshot 1 of 2/ }));

    const dialog = screen.getByRole("dialog");
    fireEvent.keyDown(dialog, { key: "ArrowRight" });
    expect(screen.getByRole("dialog")).toHaveAccessibleName(
      "Screenshot 2 of 2 from Look at the screen",
    );
    expect(screen.getByRole("dialog").querySelector("img")).toHaveAttribute("src", "blob:flow/a2");
    fireEvent.click(screen.getByRole("button", { name: "Next image" }));
    expect(screen.getByRole("dialog")).toHaveAccessibleName(
      "Screenshot 1 of 2 from Look at the screen",
    );
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
