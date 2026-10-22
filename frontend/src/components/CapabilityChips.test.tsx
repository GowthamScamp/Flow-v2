import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { useSession, type CapabilitySnapshot } from "../store/session";
import { CapabilityChips } from "./CapabilityChips";

function setCapabilities(value: Partial<CapabilitySnapshot> | null) {
  act(() => {
    useSession.setState({
      capabilities: value
        ? {
            mode: "coding",
            workspaceAvailable: true,
            webSearchAvailable: false,
            provider: {},
            permissions: {},
            ...value,
          }
        : null,
    });
  });
}

describe("CapabilityChips", () => {
  beforeEach(() => setCapabilities(null));
  afterEach(() => setCapabilities(null));

  it("renders nothing before capabilities arrive", () => {
    const { container } = render(<CapabilityChips />);

    expect(container.firstChild).toBeNull();
  });

  it("names the active search adapter, including a fallback", () => {
    render(<CapabilityChips />);
    setCapabilities({ mode: "research", webSearchAvailable: true, search: "auto:duckduckgo" });

    expect(screen.getByText("duckduckgo")).toBeInTheDocument();
  });

  it("reports each code-graph state for a coding session", () => {
    const { rerender } = render(<CapabilityChips />);

    setCapabilities({ mode: "coding", codeGraph: "building" });
    rerender(<CapabilityChips />);
    expect(screen.getByText("graph building")).toBeInTheDocument();

    setCapabilities({ mode: "coding", codeGraph: "ready" });
    rerender(<CapabilityChips />);
    expect(screen.getByText("graph ready")).toBeInTheDocument();

    setCapabilities({ mode: "coding", codeGraph: "unavailable" });
    rerender(<CapabilityChips />);
    expect(screen.getByText("no graph")).toBeInTheDocument();
  });

  it("says why there is no graph without naming a tool Flow no longer uses", () => {
    render(<CapabilityChips />);
    setCapabilities({ mode: "coding", codeGraph: "unavailable" });

    const chip = screen.getByText("no graph");
    // The index is Flow's own (ADR-029): nothing needs installing.
    expect(chip.getAttribute("title")).not.toMatch(/graphify|install/i);
    expect(chip.getAttribute("title")).toMatch(/switched off in Settings/);
  });

  it("omits the graph chip outside coding mode", () => {
    render(<CapabilityChips />);
    setCapabilities({ mode: "research", webSearchAvailable: true, codeGraph: "ready" });

    expect(screen.queryByText("graph ready")).not.toBeInTheDocument();
  });
});
