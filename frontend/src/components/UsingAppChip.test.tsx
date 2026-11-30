import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { reduce, useSession } from "../store/session";
import { normalizeServerEvent } from "../ws/events";
import { UsingAppChip } from "./UsingAppChip";

describe("UsingAppChip", () => {
  const stop = vi.fn();

  beforeEach(() => {
    stop.mockReset();
    useSession.setState({ usingApp: null, stop, stopping: false });
  });

  it("shows nothing while Flow is not using an app", () => {
    const { container } = render(<UsingAppChip />);
    expect(container).toBeEmptyDOMElement();
  });

  it("names the app, and ■ stops the run", () => {
    useSession.setState({ usingApp: "Notepad" });
    render(<UsingAppChip />);

    expect(screen.getByRole("status")).toHaveTextContent("Using Notepad");
    fireEvent.click(screen.getByRole("button", { name: "Stop using Notepad" }));
    expect(stop).toHaveBeenCalledTimes(1);
  });

  it("cannot be pressed twice while stopping", () => {
    useSession.setState({ usingApp: "Notepad", stopping: true });
    render(<UsingAppChip />);
    expect(screen.getByRole("button", { name: "Stopping…" })).toBeDisabled();
  });
});

describe("the using_app event", () => {
  function frame(app: unknown) {
    return {
      version: "2.0",
      type: "using_app",
      session_id: "s1",
      run_id: null,
      turn_id: null,
      sequence: 1,
      timestamp: 1,
      payload: { app },
    };
  }

  it("is decoded from its envelope, and null clears it", () => {
    expect(normalizeServerEvent(frame("Notepad"))).toEqual({ type: "using_app", app: "Notepad" });
    expect(normalizeServerEvent(frame(null))).toEqual({ type: "using_app", app: null });
    expect(normalizeServerEvent(frame(42))).toBeNull();
  });

  it("sets and clears the chip, and a turn's end clears it too", () => {
    const state = useSession.getState();
    expect(reduce(state, { type: "using_app", app: " Notepad " }).usingApp).toBe("Notepad");
    expect(reduce(state, { type: "using_app", app: "" }).usingApp).toBeNull();
    expect(
      reduce({ ...state, usingApp: "Notepad", busy: true }, { type: "turn_end", stopped: true })
        .usingApp,
    ).toBeNull();
  });
});
