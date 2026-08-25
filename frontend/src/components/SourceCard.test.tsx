import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SourceCard, SourceChipRow, hostHue, hostnameOf } from "./SourceCard";
import type { LiveSource } from "../store/session";

const source: LiveSource = {
  sourceId: "row-1",
  ordinal: 3,
  title: "A cited page",
  url: "https://www.example.com/articles/one?x=1",
  toolCallId: "call-1",
};

describe("SourceCard", () => {
  it("shows the hostname, ordinal, and a letter avatar", () => {
    render(<SourceChipRow sources={[source]} />);

    expect(screen.getByText("example.com")).toBeInTheDocument();
    expect(screen.getByText("[3]")).toBeInTheDocument();
    expect(screen.getByText("E")).toBeInTheDocument();
  });

  it("never renders a remote image — the CSP forbids one", () => {
    const { container } = render(<SourceChipRow sources={[source]} />);

    expect(container.querySelector("img")).toBeNull();
  });

  it("renders nothing for an empty list", () => {
    const { container } = render(<SourceChipRow sources={[]} />);

    expect(container.firstChild).toBeNull();
  });

  it("derives a stable hue per hostname", () => {
    expect(hostHue("example.com")).toBe(hostHue("example.com"));
    expect(hostHue("example.com")).not.toBe(hostHue("other.org"));
    expect(hostHue("example.com")).toBeGreaterThanOrEqual(0);
    expect(hostHue("example.com")).toBeLessThan(360);
  });

  it("strips www and tolerates a malformed URL", () => {
    expect(hostnameOf("https://www.example.com/x")).toBe("example.com");
    expect(hostnameOf("not a url")).toBe("not a url");
  });

  it("falls back to the hostname when a card has no title", () => {
    render(<SourceCard source={{ ...source, title: null }} />);

    expect(screen.getAllByText("example.com").length).toBeGreaterThan(0);
  });
});

describe("SourceChip link safety", () => {
  it("links out for ordinary http(s) sources", () => {
    render(<SourceChipRow sources={[source]} />);

    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", source.url);
    expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
  });

  it("renders a non-navigable chip for a non-http scheme", () => {
    // No producer stores such a URL today, but React does not sanitize href,
    // so the guard lives here rather than relying on every upstream writer.
    render(
      <SourceChipRow
        sources={[{ ...source, url: "javascript:alert(document.domain)" }]}
      />
    );

    expect(screen.queryByRole("link")).toBeNull();
    expect(document.querySelector(".source-chip-inert")).not.toBeNull();
  });
});
