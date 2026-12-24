import { fireEvent, render as renderBare, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { AppSettings, Bootstrap } from "../../api/types";
import { ConfirmProvider } from "../ConfirmDialog";
import { DesktopSection } from "./DesktopSection";

/** Restarting asks first, so the section needs the question's host. */
const render = (ui: ReactElement) => renderBare(<ConfirmProvider>{ui}</ConfirmProvider>);

afterEach(() => {
  delete window.flowDesktop;
  vi.unstubAllGlobals();
});

test.each([true, false])(
  "diagnostics export reports saved=%s and disables duplicate requests",
  async (saved) => {
    const exportDiagnostics = vi.fn().mockResolvedValue({ saved });
    window.flowDesktop = {
      platform: "win32",
      exportDiagnostics,
    } as unknown as FlowDesktopBridge;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "ok" }) }),
    );
    const bootstrap = {
      security: { credential_store: "test", credential_store_durable: false },
    } as unknown as Bootstrap;
    render(
      <DesktopSection
        bootstrap={bootstrap}
        draft={{} as AppSettings}
        setDraft={vi.fn()}
        view="diagnostics"
      />,
    );
    const button = screen.getByRole("button", { name: "Export diagnostics" });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    expect(
      await screen.findByText(saved ? "Diagnostics saved." : "Diagnostics export cancelled."),
    ).toBeVisible();
    expect(exportDiagnostics).toHaveBeenCalledTimes(1);
    expect(button).not.toBeDisabled();
  },
);

test("asks before a restart stops what is running, then checks the backend again", async () => {
  const restartBackend = vi.fn().mockResolvedValue({ ok: true });
  window.flowDesktop = { platform: "win32", restartBackend } as unknown as FlowDesktopBridge;
  const health = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "ok" }) });
  vi.stubGlobal("fetch", health);
  render(
    <DesktopSection
      bootstrap={
        {
          security: { credential_store: "memory", credential_store_durable: false },
        } as unknown as Bootstrap
      }
      draft={{} as AppSettings}
      setDraft={vi.fn()}
      view="diagnostics"
    />,
  );
  // A key that will not survive closing Flow has to be said, not called "process only".
  expect(screen.getByText(/In memory, until Flow closes/)).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Restart backend" }));
  const question = await screen.findByRole("alertdialog");
  expect(question).toHaveTextContent("Anything running is stopped");
  expect(restartBackend).not.toHaveBeenCalled();
  fireEvent.click(within(question).getByRole("button", { name: "Restart" }));

  expect(await screen.findByText("Local backend restarted.")).toBeVisible();
  await waitFor(() => expect(health).toHaveBeenCalledTimes(2));
});

test("says what it notifies about, and turns it off in the draft", () => {
  window.flowDesktop = { platform: "win32" } as unknown as FlowDesktopBridge;
  const desktop = {
    launch_on_startup: false,
    restore_window: true,
    open_logs_on_error: false,
    notify_when_done: true,
  };
  const setDraft = vi.fn();
  render(
    <DesktopSection
      bootstrap={{ security: {} } as unknown as Bootstrap}
      draft={{ desktop } as AppSettings}
      setDraft={setDraft}
      view="desktop"
    />,
  );
  expect(screen.getByText(/a task is waiting for your answer/)).toBeVisible();
  // Flow's research starts without a plan to review; nothing waits for one.
  expect(screen.queryByText(/research plan/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Notify me when Flow needs me, or a long run ends"));
  expect(setDraft).toHaveBeenCalledWith({ desktop: { ...desktop, notify_when_done: false } });
});

const PREFERENCES = {
  desktop: {
    launch_on_startup: false,
    restore_window: true,
    open_logs_on_error: true,
    notify_when_done: true,
  },
} as unknown as AppSettings;
const SECURITY = {
  security: { credential_store: "test", credential_store_durable: true },
} as unknown as Bootstrap;

test("opens Flow's data folder, and says so when it could not", async () => {
  const openFolder = vi.fn().mockResolvedValueOnce(true).mockResolvedValueOnce(false);
  window.flowDesktop = { platform: "win32", openFolder } as unknown as FlowDesktopBridge;
  render(
    <DesktopSection bootstrap={SECURITY} draft={PREFERENCES} setDraft={vi.fn()} view="desktop" />,
  );
  const button = screen.getByRole("button", { name: "Open Flow's data folder" });

  fireEvent.click(button);
  await waitFor(() => expect(openFolder).toHaveBeenCalledWith("data"));
  expect(screen.queryByText("The folder could not be opened.")).not.toBeInTheDocument();

  fireEvent.click(button);
  expect(await screen.findByText("The folder could not be opened.")).toBeInTheDocument();
});

test("offers no folder in a browser, which cannot open one", () => {
  render(
    <DesktopSection bootstrap={SECURITY} draft={PREFERENCES} setDraft={vi.fn()} view="desktop" />,
  );

  expect(screen.queryByRole("button", { name: /data folder/ })).not.toBeInTheDocument();
});
