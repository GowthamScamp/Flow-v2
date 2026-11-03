import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PlanApprovalCard } from "./PlanApprovalCard";

describe("PlanApprovalCard", () => {
  it("offers Edit first and Auto second, and says nothing has changed", () => {
    const onApprove = vi.fn();
    render(<PlanApprovalCard onApprove={onApprove} disabled={false} />);

    expect(screen.getByRole("region", { name: "Approve the plan" })).toHaveTextContent(
      "Nothing has changed yet",
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue as Edit" }));
    expect(onApprove).toHaveBeenLastCalledWith("supervised");
    fireEvent.click(screen.getByRole("button", { name: "Continue as Auto" }));
    expect(onApprove).toHaveBeenLastCalledWith("auto_edit");
  });

  it("cannot be pressed twice while the mode changes", () => {
    render(<PlanApprovalCard onApprove={vi.fn()} disabled />);

    expect(screen.getByRole("button", { name: "Continue as Edit" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Continue as Auto" })).toBeDisabled();
  });
});
