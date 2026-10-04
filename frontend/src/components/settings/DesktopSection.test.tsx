import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { AppSettings, Bootstrap } from "../../api/types";
import { DesktopSection } from "./DesktopSection";

afterEach(() => {
  delete window.openFridayDesktop;
  vi.unstubAllGlobals();
});

test.each([true, false])(
  "diagnostics export reports saved=%s and disables duplicate requests",
  async (saved) => {
    const exportDiagnostics = vi.fn().mockResolvedValue({ saved });
    window.openFridayDesktop = {
      platform: "win32",
      exportDiagnostics,
    } as unknown as FridayDesktopBridge;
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
