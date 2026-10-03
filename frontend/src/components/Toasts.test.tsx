import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSession } from "../store/session";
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

  it("renders nothing when the feed is empty", () => {
    const { container } = render(<Toasts />);

    expect(container.firstChild).toBeNull();
  });

  it("renders the notification feed that previously had no surface", () => {
    render(<Toasts />);
    pushNotification("warning", "Search provider fallback");

    expect(screen.getByText("Search provider fallback")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Notifications" })).toBeInTheDocument();
  });

  it("dismisses a toast on request", () => {
    render(<Toasts />);
    pushNotification("info", "open Friday task completed");

    act(() => screen.getByRole("button", { name: /Dismiss/ }).click());

    expect(screen.queryByText("open Friday task completed")).not.toBeInTheDocument();
  });

  it("auto-expires info toasts but keeps errors until dismissed", async () => {
    vi.useFakeTimers();
    render(<Toasts />);
    pushNotification("info", "Transient notice");
    pushNotification("error", "open Friday task failed");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(9_000);
    });

    expect(screen.queryByText("Transient notice")).not.toBeInTheDocument();
    expect(screen.getByText("open Friday task failed")).toBeInTheDocument();
  });
});
