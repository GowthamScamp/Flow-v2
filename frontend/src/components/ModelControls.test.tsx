import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ModelControls, unknownCapabilities } from "./ModelControls";

it("never offers disabling mandatory reasoning, including editable metadata", () => {
  render(
    <ModelControls
      capabilities={{
        ...unknownCapabilities,
        reasoning: true,
        reasoning_mandatory: true,
        reasoning_efforts: ["none", "low", "high"],
      }}
      onCapabilities={vi.fn()}
      reasoning={null}
      onReasoning={vi.fn()}
      editable
    />,
  );
  expect(screen.queryByRole("checkbox", { name: "none" })).not.toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "none" })).not.toBeInTheDocument();
  expect(screen.getByRole("option", { name: "low" })).toBeInTheDocument();
});
