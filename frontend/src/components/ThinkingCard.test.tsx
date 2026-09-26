import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ThinkingCard } from "./ThinkingCard";
import type { ThinkingCard as ThinkingCardItem } from "../store/session";

function card(overrides: Partial<ThinkingCardItem> = {}): ThinkingCardItem {
  return {
    kind: "thinking",
    id: "t1",
    text: "weighing the options",
    streaming: false,
    tokens: null,
    startedAt: 1_000,
    endedAt: 3_400,
    ...overrides,
  };
}

describe("ThinkingCard", () => {
  it("starts collapsed, because reasoning is context and not the answer", () => {
    render(<ThinkingCard card={card()} />);

    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("weighing the options")).not.toBeInTheDocument();
  });

  it("reveals the reasoning when expanded", () => {
    render(<ThinkingCard card={card()} />);
    fireEvent.click(screen.getByRole("button"));

    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("weighing the options")).toBeInTheDocument();
  });

  it("opens while reasoning streams and collapses when the answer begins", () => {
    const { rerender } = render(
      <ThinkingCard card={card({ streaming: true, endedAt: null })} />
    );

    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("weighing the options")).toBeInTheDocument();

    rerender(<ThinkingCard card={card({ streaming: false })} />);
    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("weighing the options")).not.toBeInTheDocument();
  });

  it("respects a manual collapse while reasoning is still streaming", () => {
    const live = card({ streaming: true, endedAt: null });
    const { rerender } = render(<ThinkingCard card={live} />);

    fireEvent.click(screen.getByRole("button"));
    rerender(<ThinkingCard card={{ ...live, text: `${live.text} now` }} />);

    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "false");
  });

  it("marks a derived count as approximate", () => {
    // 20 characters at 4 chars/token. Presenting this as exact would be a lie
    // about a number the user may well act on.
    render(<ThinkingCard card={card({ tokens: null })} />);

    expect(screen.getByText("~5 thinking tokens")).toBeInTheDocument();
  });

  it("shows a provider-reported count without the approximation marker", () => {
    render(<ThinkingCard card={card({ tokens: 1234 })} />);

    expect(screen.getByText("1,234 thinking tokens")).toBeInTheDocument();
    expect(screen.queryByText(/~/)).not.toBeInTheDocument();
  });

  it("says Thinking while live and Thought once finished", () => {
    const { rerender } = render(
      <ThinkingCard card={card({ streaming: true, endedAt: null })} />
    );
    expect(screen.getByText("Thinking")).toBeInTheDocument();

    rerender(<ThinkingCard card={card({ streaming: false })} />);
    expect(screen.getByText("Thought")).toBeInTheDocument();
  });

  it("reports how long thinking took, from the sealed timestamps", () => {
    render(<ThinkingCard card={card({ startedAt: 1_000, endedAt: 3_400 })} />);

    expect(screen.getByText("2.4s")).toBeInTheDocument();
  });
});
