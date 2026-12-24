import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../../api/client";
import type { McpServer, McpSignIn } from "../../api/types";
import { ConfirmProvider } from "../ConfirmDialog";
import { isServerAddress, McpAddServer } from "./McpAddServer";
import { McpServerCard } from "./McpSection";

vi.mock("../../api/client", () => ({
  backend: { addMcpServer: vi.fn(), discoverMcpServer: vi.fn(), signInMcpServer: vi.fn() },
}));

function server(more: Partial<McpServer> = {}): McpServer {
  return {
    id: "notes",
    name: "Notes",
    transport: "http",
    command: "",
    args: [],
    env: {},
    secret_env_names: [],
    cwd: null,
    url: "https://notes.example.com/mcp",
    client_id: null,
    enabled: true,
    sending: false,
    tools: [],
    command_line: "",
    review_needed: false,
    checked_at: null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...more,
  };
}

function show(value: McpServer) {
  render(
    <ConfirmProvider>
      <McpServerCard server={value} onChanged={vi.fn()} onRemoved={vi.fn()} />
    </ConfirmProvider>,
  );
}

const discovery = { ok: false, server_name: "", changed: false, sign_in_required: false };

beforeEach(() => {
  vi.mocked(backend.addMcpServer).mockReset();
  vi.mocked(backend.discoverMcpServer).mockReset();
  vi.mocked(backend.signInMcpServer).mockReset();
});

describe("Adding a server at an address", () => {
  it.each([
    ["https://mcp.example.com", true],
    ["http://localhost:3845/mcp", true],
    ["http://127.0.0.1:3845/mcp", true],
    ["http://[::1]:3845/mcp", true],
    ["http://localhost.example.com/mcp", false],
    ["http://localhost@example.com/mcp", false],
    ["http://192.168.1.5/mcp", false],
    ["ftp://localhost/mcp", false],
  ])("%s: %s", (address, allowed) => {
    expect(isServerAddress(new URL(address))).toBe(allowed);
  });

  it("takes http on this computer, and says what else it takes", async () => {
    vi.mocked(backend.addMcpServer).mockResolvedValue(server());
    const onAdded = vi.fn();
    render(<McpAddServer onAdded={onAdded} onCancel={vi.fn()} />);
    fireEvent.click(screen.getByLabelText(/At an address/));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Design" } });
    const address = screen.getByLabelText("Address");

    fireEvent.change(address, { target: { value: "http://example.com/mcp" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("http://localhost");
    expect(backend.addMcpServer).not.toHaveBeenCalled();

    fireEvent.change(address, { target: { value: "http://127.0.0.1:3845/mcp" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(onAdded).toHaveBeenCalled());
    expect(backend.addMcpServer).toHaveBeenCalledWith(
      expect.objectContaining({ transport: "http", url: "http://127.0.0.1:3845/mcp" }),
    );
  });
});

describe("Checking a server", () => {
  it("shows what a server that did not start said last", async () => {
    vi.mocked(backend.discoverMcpServer).mockResolvedValue({
      ...discovery,
      message: "Notes closed the connection. It last said:\nloading\nAPI_KEY is required",
    });
    show(server());

    fireEvent.click(screen.getByRole("button", { name: /Check its tools/ }));

    expect(await screen.findByText("API_KEY is required")).toBeInTheDocument();
    expect(screen.getByText("loading")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Notes closed the connection.");
  });

  it("starts a sign-in again, and then hears only the new one", async () => {
    vi.mocked(backend.discoverMcpServer)
      .mockResolvedValueOnce({ ...discovery, message: "Sign in.", sign_in_required: true })
      .mockResolvedValue({ ...discovery, ok: true, message: "", tools: [] });
    const answers: ((result: McpSignIn) => void)[] = [];
    vi.mocked(backend.signInMcpServer).mockImplementation(
      () => new Promise((resolve) => answers.push(resolve)),
    );
    show(server());
    fireEvent.click(screen.getByRole("button", { name: /Check its tools/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    expect(backend.signInMcpServer).toHaveBeenCalledTimes(2);
    await act(async () => answers[0]({ ok: false, message: "This sign-in was ended." }));
    expect(screen.queryByText("This sign-in was ended.")).toBeNull();
    expect(screen.getByText(/Finish signing in in your browser/)).toBeInTheDocument();

    await act(async () => answers[1]({ ok: true, message: "Signed in to Notes." }));
    await waitFor(() => expect(backend.discoverMcpServer).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/Finish signing in in your browser/)).toBeNull();
  });
});
