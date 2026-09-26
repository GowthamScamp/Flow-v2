import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DocumentChip, SourceCard, SourceChipRow, hostHue, hostnameOf } from "./SourceCard";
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

/**
 * Library documents cite the user's own files. They share the chip idiom with
 * a web source but must never share its link behaviour: there is nothing to
 * navigate to, and a chip that looked navigable would imply the answer came
 * from somewhere public.
 */
describe("DocumentChip", () => {
  const citation = {
    documentId: "doc-1",
    ordinal: 2,
    title: "Employee Handbook.pdf",
    toolCallId: "call-3",
  };

  it("names the document and its ordinal", () => {
    render(<DocumentChip citation={citation} />);

    expect(screen.getByText("Employee Handbook.pdf")).toBeInTheDocument();
    expect(screen.getByText("[2]")).toBeInTheDocument();
  });

  it("is not a link, because there is nowhere to go", () => {
    const { container } = render(<DocumentChip citation={citation} />);

    expect(container.querySelector("a")).toBeNull();
  });

  it("renders documents alongside web sources in one row", () => {
    render(
      <SourceChipRow
        sources={[
          {
            sourceId: "row-1",
            ordinal: 1,
            title: "A page",
            url: "https://example.com/a",
            toolCallId: "call-3",
          },
        ]}
        documents={[citation]}
      />
    );

    expect(screen.getByText("example.com")).toBeInTheDocument();
    expect(screen.getByText("Employee Handbook.pdf")).toBeInTheDocument();
  });

  it("renders nothing when a call produced neither", () => {
    const { container } = render(<SourceChipRow sources={[]} documents={[]} />);

    expect(container.querySelector(".source-chip-row")).toBeNull();
  });

  it("still renders a row for documents alone", () => {
    // Chat retrieval produces documents and no web sources at all, so a row
    // gated on `sources.length` would hide every library citation.
    const { container } = render(<SourceChipRow sources={[]} documents={[citation]} />);

    expect(container.querySelector(".source-chip-row")).not.toBeNull();
  });
});
