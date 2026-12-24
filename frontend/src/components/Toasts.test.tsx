import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
import { toast, useToasts } from "../store/toasts";
import { Toasts } from "./Toasts";

function pushNotification(level: "info" | "warning" | "error", title: string) {
  act(() => {
    useSession.setState((state) => ({
      notifications: [
        ...state.notifications,
        { type: "notification", level, title, message: `${title} body` },
      ],
    }));
  });
}

describe("Toasts", () => {
  beforeEach(() => {
    act(() => useSession.setState({ notifications: [] }));
  });

  afterEach(() => {
    vi.useRealTimers();
    act(() => useSession.setState({ notifications: [] }));
  });

  it("has its live region before there is a toast, so the first one is announced", () => {
    render(<Toasts />);
    const region = screen.getByRole("region", { name: "Notifications" });

    expect(region).toHaveAttribute("aria-live", "polite");
    expect(region).toBeEmptyDOMElement();

    pushNotification("info", "First notice");
    expect(screen.getByRole("region", { name: "Notifications" })).toBe(region);
    expect(region).toHaveTextContent("First notice");
  });

  it("renders the notification feed that previously had no surface", () => {
    render(<Toasts />);
    pushNotification("warning", "Search provider fallback");

    expect(screen.getByText("Search provider fallback")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Notifications" })).toBeInTheDocument();
  });

  it("dismisses a toast on request", () => {
    render(<Toasts />);
    pushNotification("info", "Flow task completed");

    act(() => screen.getByRole("button", { name: /Dismiss/ }).click());

    expect(screen.queryByText("Flow task completed")).not.toBeInTheDocument();
  });

  it("auto-expires info toasts but keeps errors until dismissed", async () => {
    vi.useFakeTimers();
    render(<Toasts />);
    pushNotification("info", "Transient notice");
    pushNotification("error", "Flow task failed");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(9_000);
    });

    expect(screen.queryByText("Transient notice")).not.toBeInTheDocument();
    expect(screen.getByText("Flow task failed")).toBeInTheDocument();
  });

  it("does not take a toast away while it is being reached for", async () => {
    vi.useFakeTimers();
    const undo = vi.fn();
    render(<Toasts />);
    act(() => {
      toast({ level: "info", title: "Deleted “Notes”", action: { label: "Undo", run: undo } });
    });
    fireEvent.mouseEnter(screen.getByText("Deleted “Notes”").closest(".toast")!);
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(undo).toHaveBeenCalledTimes(1);
    expect(useToasts.getState().toasts).toEqual([]);

    act(() => {
      toast({ level: "info", title: "Moved" });
    });
    const next = screen.getByText("Moved").closest(".toast")!;
    fireEvent.mouseEnter(next);
    fireEvent.mouseLeave(next);
    await act(() => vi.advanceTimersByTimeAsync(9_000));
    expect(screen.queryByText("Moved")).not.toBeInTheDocument();
  });
});
