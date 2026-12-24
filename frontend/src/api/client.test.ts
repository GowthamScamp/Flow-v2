import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Every request the app makes goes through `api()`, and until now nothing
 * exercised it. `contract.assertions.ts` checks the *shapes* at compile time,
 * which says nothing about the runtime behaviour that actually breaks: whether
 * the bearer token is attached, whether a timeout is distinguishable from a
 * user cancelling, and whether a server error message survives to the UI.
 *
 * `client.ts` caches the auth token in module scope on first use, so each test
 * imports a fresh copy -- otherwise the first test's token leaks into the rest
 * and the later assertions pass for the wrong reason.
 */

const fetchMock = vi.fn();

type DesktopBridge = { getAuthToken?: () => Promise<string | null> };

async function freshClient(bridge?: DesktopBridge) {
  vi.resetModules();
  const holder = window as unknown as { flowDesktop?: DesktopBridge };
  if (bridge) holder.flowDesktop = bridge;
  else delete holder.flowDesktop;
  return import("./client");
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: async () => body,
    headers: new Headers(),
  } as unknown as Response;
}

/** A response whose body is not JSON at all -- an HTML error page, say. */
function undecodableResponse(status: number): Response {
  return {
    ok: status < 400,
    status,
    json: async () => {
      throw new SyntaxError("Unexpected token < in JSON at position 0");
    },
    headers: new Headers(),
  } as unknown as Response;
}

/** Never settles until the request is aborted, then rejects with the reason. */
function hangsUntilAborted() {
  return (_url: string, init: RequestInit) =>
    new Promise((_resolve, reject) => {
      const signal = init.signal as AbortSignal;
      if (signal.aborted) reject(signal.reason);
      signal.addEventListener("abort", () => reject(signal.reason), { once: true });
    });
}

/** Resolve the headers immediately, then keep the selected body reader pending. */
function headersThenBodyHangs(reader: "json" | "blob") {
  return (_url: string, init: RequestInit) => {
    const signal = init.signal as AbortSignal;
    const pendingBody = () =>
      new Promise<never>((_resolve, reject) => {
        const rejectWithReason = () => reject(signal.reason);
        if (signal.aborted) {
          rejectWithReason();
          return;
        }
        signal.addEventListener("abort", rejectWithReason, { once: true });
      });
    return Promise.resolve({
      ok: true,
      status: 200,
      json: reader === "json" ? pendingBody : async () => ({ ok: true }),
      blob: reader === "blob" ? pendingBody : async () => new Blob(),
      headers: new Headers(),
    } as unknown as Response);
  };
}

function lastCall() {
  return fetchMock.mock.calls[fetchMock.mock.calls.length - 1];
}

function lastHeaders(): Headers {
  return lastCall()[1].headers as Headers;
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("authentication", () => {
  it("attaches the token the desktop shell minted", async () => {
    const { api } = await freshClient({ getAuthToken: async () => "shell-token" });
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");

    expect(lastHeaders().get("authorization")).toBe("Bearer shell-token");
  });

  it("sends no authorization header in a browser with no desktop bridge", async () => {
    // The dev server runs the same app with no Electron preload. Sending
    // "Bearer null" would be worse than sending nothing: the backend would
    // reject it rather than fall through to its no-auth development mode.
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");

    expect(lastHeaders().has("authorization")).toBe(false);
  });

  it("asks the shell for the token once and reuses it", async () => {
    // Deliberate: the token is fixed for the life of the renderer, and every
    // backend restart reloads the window, which resets this module.
    const getAuthToken = vi.fn(async () => "shell-token");
    const { api } = await freshClient({ getAuthToken });
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");
    await api("/settings");
    await api("/sessions");

    expect(getAuthToken).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("degrades to no header when the shell refuses the token", async () => {
    const { api } = await freshClient({
      getAuthToken: async () => {
        throw new Error("IPC unavailable");
      },
    });
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    // The request must still be made -- a token failure is not a reason to
    // swallow the call, because the backend may not require one.
    await api("/bootstrap");

    expect(lastHeaders().has("authorization")).toBe(false);
  });
});

describe("a token the shell could not give at first", () => {
  it("is asked for again with the next request", async () => {
    const getAuthToken = vi
      .fn<() => Promise<string | null>>()
      .mockRejectedValueOnce(new Error("IPC busy"))
      .mockResolvedValue("shell-token");
    const { api } = await freshClient({ getAuthToken });
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");
    expect(lastHeaders().has("authorization")).toBe(false);
    await api("/bootstrap");

    expect(lastHeaders().get("authorization")).toBe("Bearer shell-token");
  });
});

describe("a long history", () => {
  it("is read page after page, each from where the last one ended", async () => {
    const { backend } = await freshClient();
    const task = (id: string) => ({ id, mode: "chat", title: "(untitled)" });
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({ sessions: [task("a")], next_cursor: 12.5, next_cursor_id: "a/1" }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ sessions: [task("b")], next_cursor: null, next_cursor_id: null }),
      );

    const rows = await backend.allSessions("work");

    expect(rows.map((row) => row.id)).toEqual(["a", "b"]);
    expect(rows[1].title).toBe("Untitled task");
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/v1/sessions?mode=work&limit=200",
      "/api/v1/sessions?mode=work&limit=200&cursor=12.5&cursor_id=a%2F1",
    ]);
  });
});

describe("request shaping", () => {
  it("declares a JSON content type only when it actually sends a body", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/sessions");
    expect(lastHeaders().has("content-type")).toBe(false);

    await api("/sessions", { method: "POST", body: JSON.stringify({ mode: "chat" }) });
    expect(lastHeaders().get("content-type")).toBe("application/json");
  });

  it("never serves a request from the HTTP cache", async () => {
    // The backend is local and its state changes constantly; a cached
    // /bootstrap would show a provider the user just deleted.
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");

    expect(lastCall()[1].cache).toBe("no-store");
  });

  it("prefixes the versioned API root", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/sessions");

    expect(lastCall()[0]).toBe("/api/v1/sessions");
  });
});

describe("timeout versus cancellation", () => {
  it("reports a timeout in its own words, not as a raw AbortError", async () => {
    vi.useFakeTimers();
    const { api } = await freshClient();
    fetchMock.mockImplementation(hangsUntilAborted());

    const pending = api("/bootstrap", {}, 5_000);
    const settled = expect(pending).rejects.toThrow("Request timed out after 5 seconds");
    await vi.advanceTimersByTimeAsync(5_000);
    await settled;
  });

  it("lets a caller's own cancellation surface unchanged", async () => {
    // The distinction matters: a timeout is a fault worth showing, while a
    // cancellation is the user changing their mind and must stay silent. If
    // both arrived as "Request timed out" the UI would cry wolf on every
    // navigation that abandons an in-flight request.
    const { api } = await freshClient();
    fetchMock.mockImplementation(hangsUntilAborted());
    const controller = new AbortController();

    const pending = api("/bootstrap", { signal: controller.signal }, 30_000);
    controller.abort(new DOMException("navigated away", "AbortError"));

    await expect(pending).rejects.toThrow("navigated away");
  });

  it("stops the timeout clock once a request has succeeded", async () => {
    // A timer left running holds the callback -- and everything it closes over
    // -- alive for the full timeout after the request is long done.
    const clearSpy = vi.spyOn(window, "clearTimeout");
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await api("/bootstrap");

    expect(clearSpy).toHaveBeenCalled();
    clearSpy.mockRestore();
  });

  it("keeps the timeout active while a JSON response body is being read", async () => {
    vi.useFakeTimers();
    const { api } = await freshClient();
    fetchMock.mockImplementation(headersThenBodyHangs("json"));

    const pending = api("/bootstrap", {}, 5_000);
    const settled = expect(pending).rejects.toThrow("Request timed out after 5 seconds");
    await vi.advanceTimersByTimeAsync(5_000);
    await settled;
  });

  it("keeps the timeout active while an exported report body is being read", async () => {
    vi.useFakeTimers();
    const { backend } = await freshClient();
    fetchMock.mockImplementation(headersThenBodyHangs("blob"));

    const pending = backend.exportReport("report-1", "pdf");
    const settled = expect(pending).rejects.toThrow("Report export timed out");
    await vi.advanceTimersByTimeAsync(120_000);
    await settled;
  });
});

describe("error reporting", () => {
  it("preserves structured error codes, recovery hints and request IDs", async () => {
    const { api, ApiError } = await freshClient();
    fetchMock.mockResolvedValue(
      jsonResponse(
        {
          code: "provider_rate_limited",
          message: "Provider is busy.",
          hint: "Wait before retrying.",
          request_id: "request-123",
          detail: { message: "legacy provider detail" },
        },
        429,
      ),
    );
    const error = await api("/providers/x/test").catch((failure: unknown) => failure);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 429,
      code: "provider_rate_limited",
      hint: "Wait before retrying.",
      requestId: "request-123",
    });
    expect(String(error)).toContain("Wait before retrying.");
    expect(String(error)).not.toContain("legacy provider detail");
  });

  it("surfaces the message FastAPI put in detail", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(
      jsonResponse(
        { detail: { message: "provider profile is disabled", code: "provider_disabled" } },
        409,
      ),
    );

    await expect(api("/providers/x/test")).rejects.toThrow("provider profile is disabled");
  });

  it("says why a report could not be exported, not only that it failed", async () => {
    const { backend } = await freshClient();
    fetchMock.mockResolvedValue(
      jsonResponse({ detail: { message: "This report has no sources to export." } }, 409),
    );

    await expect(backend.exportReport("r1", "bibtex")).rejects.toThrow(
      "This report has no sources to export.",
    );
  });

  it("surfaces a plain string detail", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ detail: "workspace not found" }, 404));

    await expect(api("/workspaces/x")).rejects.toThrow("workspace not found");
  });

  it("falls back to the status when the body carries no message", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(jsonResponse({ unexpected: true }, 500));

    await expect(api("/sessions")).rejects.toThrow("Request failed (500)");
  });

  it("survives an error body that is not JSON at all", async () => {
    // A proxy or the SPA catch-all can return HTML. Parsing must not throw a
    // SyntaxError over the top of the real HTTP failure.
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(undecodableResponse(502));

    await expect(api("/sessions")).rejects.toThrow("Request failed (502)");
  });

  it("stringifies a structured message rather than rendering [object Object]", async () => {
    const { api } = await freshClient();
    fetchMock.mockResolvedValue(
      jsonResponse({ detail: [{ loc: ["body", "mode"], msg: "field required" }] }, 422),
    );

    await expect(api("/sessions", { method: "POST", body: "{}" })).rejects.toThrow(
      /field required/,
    );
  });
});
