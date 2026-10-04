import { useEffect } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import App from "./App";
import { MemoryNavigationProvider, useNavigate } from "./app/navigation";
import type { Bootstrap } from "./api/types";
import { useApp } from "./store/app";
import { useTheme } from "./store/theme";

const lifecycle = vi.hoisted(() => ({ mount: vi.fn(), unmount: vi.fn() }));
vi.mock("./components/Workbench", () => ({
  Workbench: function StubWorkbench() {
    const navigate = useNavigate();
    useEffect(() => {
      lifecycle.mount();
      return () => lifecycle.unmount();
    }, []);
    return <button onClick={() => navigate("/chat/persisted-session")}>Assign session ID</button>;
  },
}));
vi.mock("./components/ApprovalDialog", () => ({ ApprovalDialog: () => null }));
vi.mock("./components/TaskCenter", () => ({ TaskCenter: () => null }));
vi.mock("./components/Toasts", () => ({ Toasts: () => null }));

test("assigning a draft's session ID preserves the mounted workbench", async () => {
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
  render(
    <MemoryNavigationProvider initialPath="/chat/new">
      <App />
    </MemoryNavigationProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Assign session ID" }));
  expect(lifecycle.mount).toHaveBeenCalledTimes(1);
  expect(lifecycle.unmount).not.toHaveBeenCalled();
});
