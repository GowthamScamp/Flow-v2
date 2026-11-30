import { useEffect } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { MemoryNavigationProvider, useLocation, useNavigate } from "./app/navigation";
import type { Bootstrap } from "./api/types";
import { useApp } from "./store/app";
import { useTheme } from "./store/theme";

const lifecycle = vi.hoisted(() => ({ mount: vi.fn(), unmount: vi.fn() }));
vi.mock("./components/Workbench", () => ({
  Workbench: function StubWorkbench({ mode }: { mode: string }) {
    const navigate = useNavigate();
    const location = useLocation();
    useEffect(() => {
      lifecycle.mount();
      return () => lifecycle.unmount();
    }, []);
    return (
      <>
        <p data-testid="route">{`${mode} ${location.pathname}${location.search}`}</p>
        <button onClick={() => navigate("/work/persisted-session")}>Assign session ID</button>
      </>
    );
  },
}));
vi.mock("./components/ApprovalDialog", () => ({ ApprovalDialog: () => null }));
vi.mock("./components/TaskCenter", () => ({ TaskCenter: () => null }));
vi.mock("./components/Toasts", () => ({ Toasts: () => null }));

beforeEach(() => {
  lifecycle.mount.mockClear();
  lifecycle.unmount.mockClear();
  useApp.setState({
    loading: false,
    error: null,
    initialize: vi.fn().mockResolvedValue(undefined),
    // Only route and appearance fields are read; the workbench is isolated.
    bootstrap: {
      onboarding_required: false,
      settings: {
        updated_at: "2026-10-04T00:00:00Z",
        appearance: { theme: "dark", font_scale: 1, reduced_motion: false },
      },
      sessions: [],
    } as unknown as Bootstrap,
  });
  useTheme.setState({ init: vi.fn(), adopt: vi.fn() });
});

function renderAt(path: string) {
  return render(
    <MemoryNavigationProvider initialPath={path}>
      <App />
    </MemoryNavigationProvider>,
  );
}

test("assigning a draft's session ID preserves the mounted workbench", async () => {
  renderAt("/work/new");
  fireEvent.click(await screen.findByRole("button", { name: "Assign session ID" }));
  expect(lifecycle.mount).toHaveBeenCalledTimes(1);
  expect(lifecycle.unmount).not.toHaveBeenCalled();
});

test("Ctrl+1 and Ctrl+2 switch to Work and Code, each at its last item", async () => {
  localStorage.setItem("flow:mode-sessions", JSON.stringify({ work: "w1", coding: "c1" }));
  renderAt("/work/w1");
  expect(await screen.findByTestId("route")).toHaveTextContent("work /work/w1");

  fireEvent.keyDown(window, { key: "2", ctrlKey: true });
  expect(await screen.findByTestId("route")).toHaveTextContent("coding /coding/c1");
  fireEvent.keyDown(window, { key: "1", ctrlKey: true });
  expect(await screen.findByTestId("route")).toHaveTextContent("work /work/w1");
  // Shift or Alt with the digit is some other shortcut, not a mode switch.
  fireEvent.keyDown(window, { key: "2", ctrlKey: true, shiftKey: true });
  expect(screen.getByTestId("route")).toHaveTextContent("work /work/w1");
  localStorage.clear();
});

test.each([
  ["/chat/abc", "work /work/abc"],
  ["/research/abc", "work /work/abc"],
  ["/research/new", "work /work/new?research=1"],
  ["/coding/abc", "coding /coding/abc"],
])("a 2.x route %s opens as %s", async (path, expected) => {
  renderAt(path);
  expect(await screen.findByTestId("route")).toHaveTextContent(expected);
  // The old route is never drawn first, so the workbench mounts once.
  expect(lifecycle.mount).toHaveBeenCalledTimes(1);
});
