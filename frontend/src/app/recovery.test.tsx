import { render, screen, fireEvent } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";
import { installRendererErrorHandlers, loadWithRetry } from "./recovery";
import { useSession } from "../store/session";
import { backend } from "../api/client";

vi.mock("../api/client", () => ({
  backend: { reportClientError: vi.fn().mockResolvedValue(null) },
}));

afterEach(() => vi.restoreAllMocks());

test("a panel failure preserves its sibling and can be retried", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const dispose = installRendererErrorHandlers();
  let failing = true;
  function Panel() {
    if (failing) throw new Error("private renderer detail");
    return <p>Panel recovered</p>;
  }
  render(
    <>
      <p>Conversation remains available</p>
      <ErrorBoundary panel name="Task details">
        <Panel />
      </ErrorBoundary>
    </>,
  );
  expect(screen.getByText("Conversation remains available")).toBeVisible();
  expect(screen.queryByText("private renderer detail")).not.toBeInTheDocument();
  failing = false;
  fireEvent.click(screen.getByRole("button", { name: "Retry Task details" }));
  expect(screen.getByText("Panel recovered")).toBeVisible();
  dispose();
});

test("a transient lazy import is retried once", async () => {
  const loader = vi
    .fn()
    .mockRejectedValueOnce(new TypeError("Failed to fetch dynamically imported module"))
    .mockResolvedValue({ default: () => null });
  await expect(loadWithRetry(loader)).resolves.toHaveProperty("default");
  expect(loader).toHaveBeenCalledTimes(2);
});

test("lazy imports stop after two chunk failures and do not retry unrelated errors", async () => {
  const failure = new TypeError("Failed to fetch dynamically imported module");
  const chunkLoader = vi.fn().mockRejectedValue(failure);
  await expect(loadWithRetry(chunkLoader)).rejects.toBe(failure);
  expect(chunkLoader).toHaveBeenCalledTimes(2);
  const otherFailure = new Error("Invalid module configuration");
  const otherLoader = vi.fn().mockRejectedValue(otherFailure);
  await expect(loadWithRetry(otherLoader)).rejects.toBe(otherFailure);
  expect(otherLoader).toHaveBeenCalledTimes(1);
});

test("unhandled rejections are bounded and handlers are removed on disposal", async () => {
  useSession.setState({ notifications: [] });
  vi.mocked(backend.reportClientError).mockClear();
  const dispose = installRendererErrorHandlers();
  for (let index = 0; index < 25; index += 1) {
    const event = new Event("unhandledrejection", { cancelable: true });
    Object.defineProperty(event, "reason", { value: new Error("private rejected content") });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  }
  await Promise.resolve();
  expect(useSession.getState().notifications).toHaveLength(20);
  expect(backend.reportClientError).toHaveBeenCalledTimes(1);
  expect(backend.reportClientError).toHaveBeenCalledWith({
    kind: "unhandledrejection",
    name: "Error",
    surface: "Application",
  });
  dispose();
  const afterDisposal = new Event("unhandledrejection", { cancelable: true });
  window.dispatchEvent(afterDisposal);
  expect(afterDisposal.defaultPrevented).toBe(false);
});

test("global failures notify and report metadata without sending error content", async () => {
  useSession.setState({ notifications: [] });
  const dispose = installRendererErrorHandlers();
  try {
    const event = new ErrorEvent("error", {
      error: new Error("private renderer detail"),
      cancelable: true,
    });
    window.dispatchEvent(event);
    await Promise.resolve();
    expect(event.defaultPrevented).toBe(true);
    expect(useSession.getState().notifications.at(-1)?.level).toBe("error");
    expect(JSON.stringify(vi.mocked(backend.reportClientError).mock.calls)).not.toContain(
      "private renderer detail",
    );
  } finally {
    dispose();
  }
});
