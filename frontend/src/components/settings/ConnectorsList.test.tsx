import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { Connector, ConnectorSignIn } from "../../api/types";
import { ConfirmProvider } from "../ConfirmDialog";
import { ConnectorsList } from "./ConnectorsList";

vi.mock("../../api/client", () => ({
  backend: {
    connectors: vi.fn(),
    updateConnector: vi.fn(),
    signInConnector: vi.fn(),
    signOutConnector: vi.fn(),
  },
}));

function connector(more: Partial<Connector> = {}): Connector {
  return {
    id: "outlook",
    name: "Outlook",
    description: "Your mail and calendar.",
    provider: "Microsoft",
    state: "signed_out",
    message: "",
    client_id: "11111111-2222-3333-4444-555555555555",
    client_id_env: "FLOW_MS_CLIENT_ID",
    enabled: true,
    sending: false,
    tools: [],
    ...more,
  };
}

function show() {
  return render(
    <ConfirmProvider>
      <ConnectorsList />
    </ConfirmProvider>,
  );
}

describe("Settings → Apps & connectors → Connectors", () => {
  beforeEach(() => {
    vi.mocked(backend.connectors).mockReset();
    vi.mocked(backend.updateConnector).mockReset();
    vi.mocked(backend.signInConnector).mockReset();
    vi.mocked(backend.signOutConnector).mockReset();
  });

  it("asks for an app id first, and saves it", async () => {
    const setUp = connector({
      state: "needs_setup",
      client_id: null,
      message: "Outlook needs an app id from Microsoft Entra.",
    });
    vi.mocked(backend.connectors).mockResolvedValue([setUp]);
    vi.mocked(backend.updateConnector).mockResolvedValue(
      connector({ client_id: "abc", state: "signed_out" }),
    );
    show();

    expect(await screen.findByText("Outlook needs an app id from Microsoft Entra.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/app \(client\) id, or set FLOW_MS_CLIENT_ID/), {
      target: { value: "  abc " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save app id" }));

    await waitFor(() =>
      expect(backend.updateConnector).toHaveBeenCalledWith("outlook", { client_id: "abc" }),
    );
    expect(await screen.findByText("App id saved.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("signs in through the browser and shows the new state", async () => {
    vi.mocked(backend.connectors).mockResolvedValue([connector()]);
    vi.mocked(backend.signInConnector).mockResolvedValue({
      ok: true,
      message: "Signed in to Outlook.",
      connector: connector({ state: "signed_in" }),
    });
    show();

    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Signed in to Outlook.")).toBeInTheDocument();
    expect(backend.signInConnector).toHaveBeenCalledWith("outlook");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("starts a sign-in again when its page was closed, and hears only the new one", async () => {
    vi.mocked(backend.connectors).mockResolvedValue([connector()]);
    const answers: ((result: ConnectorSignIn) => void)[] = [];
    vi.mocked(backend.signInConnector).mockImplementation(
      () => new Promise((resolve) => answers.push(resolve)),
    );
    show();

    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    expect(backend.signInConnector).toHaveBeenCalledTimes(2);
    await act(async () =>
      answers[0]({ ok: false, message: "This sign-in was ended.", connector: connector() }),
    );
    expect(screen.queryByText("This sign-in was ended.")).toBeNull();
    expect(screen.getByText(/Finish signing in in your browser/)).toBeInTheDocument();

    await act(async () =>
      answers[1]({
        ok: true,
        message: "Signed in to Outlook.",
        connector: connector({ state: "signed_in" }),
      }),
    );
    expect(screen.getByText("Signed in to Outlook.")).toBeInTheDocument();
    expect(screen.queryByText(/Finish signing in in your browser/)).toBeNull();
  });

  it("says why signing in did not finish", async () => {
    vi.mocked(backend.connectors).mockResolvedValue([connector()]);
    vi.mocked(backend.signInConnector).mockResolvedValue({
      ok: false,
      message: "The sign-in page was closed.",
      connector: connector(),
    });
    show();

    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("The sign-in page was closed.")).toBeInTheDocument();
  });

  it("signs out only after the user confirms", async () => {
    vi.mocked(backend.connectors).mockResolvedValue([connector({ state: "signed_in" })]);
    vi.mocked(backend.signOutConnector).mockResolvedValue(connector());
    show();

    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(backend.signOutConnector).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: /^Sign out$/, hidden: false }));

    await waitFor(() => expect(backend.signOutConnector).toHaveBeenCalledWith("outlook"));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("turns a connector off and Sending on", async () => {
    vi.mocked(backend.connectors).mockResolvedValue([connector()]);
    vi.mocked(backend.updateConnector)
      .mockResolvedValueOnce(connector({ enabled: false }))
      .mockResolvedValueOnce(connector({ enabled: false, sending: true }));
    show();

    fireEvent.click(await screen.findByLabelText("Use Outlook in Work"));
    await waitFor(() =>
      expect(backend.updateConnector).toHaveBeenCalledWith("outlook", { enabled: false }),
    );
    fireEvent.click(screen.getByLabelText("Sending"));
    await waitFor(() =>
      expect(backend.updateConnector).toHaveBeenLastCalledWith("outlook", { sending: true }),
    );
  });

  it("offers a retry when the list cannot be loaded", async () => {
    vi.mocked(backend.connectors)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce([connector()]);
    show();

    expect(await screen.findByText("offline")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Outlook")).toBeInTheDocument();
  });
});
