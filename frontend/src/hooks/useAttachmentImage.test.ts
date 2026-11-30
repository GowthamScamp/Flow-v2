import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { attachmentContentPath, useAttachmentImageUrl } from "./useAttachmentImage";

vi.mock("../api/client", () => ({ authToken: vi.fn(async () => "secret-token") }));

describe("useAttachmentImageUrl", () => {
  const fetchMock = vi.fn(async () => new Response(new Blob(["png"]), { status: 200 }));
  const createObjectURL = vi.fn(() => "blob:flow/1");
  const revokeObjectURL = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = revokeObjectURL;
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockClear();
    createObjectURL.mockClear();
    revokeObjectURL.mockClear();
  });

  it("fetches the bytes with the bearer token and frees them after", async () => {
    const { result, unmount } = renderHook(() => useAttachmentImageUrl("abc123"));

    await waitFor(() => expect(result.current).toBe("blob:flow/1"));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/attachments/abc123/content",
      expect.objectContaining({ headers: { authorization: "Bearer secret-token" } }),
    );
    unmount();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:flow/1");
  });

  it("asks for nothing without an id", () => {
    const { result } = renderHook(() => useAttachmentImageUrl(null));
    expect(result.current).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("escapes the id in the path", () => {
    expect(attachmentContentPath("a/b")).toBe("/api/v1/attachments/a%2Fb/content");
  });
});
