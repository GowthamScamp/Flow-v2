import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useToasts } from "../store/toasts";
import { useSavedFiles } from "./useSavedFiles";

describe("useSavedFiles", () => {
  let saved: (done: { id: string; filename: string }) => void = () => undefined;
  const stop = vi.fn();
  const showDownload = vi.fn(async () => true);

  beforeEach(() => {
    useToasts.setState({ toasts: [] });
    stop.mockReset();
    showDownload.mockReset().mockResolvedValue(true);
    window.flowDesktop = {
      onDownloadDone: (callback: typeof saved) => {
        saved = callback;
        return stop;
      },
      showDownload,
    } as unknown as FlowDesktopBridge;
  });

  afterEach(() => {
    delete window.flowDesktop;
  });

  it("names a saved file and offers to show it in its folder", async () => {
    const { unmount } = renderHook(() => useSavedFiles());
    saved({ id: "d1", filename: "Trip.docx" });

    const [toast] = useToasts.getState().toasts;
    expect(toast).toMatchObject({ level: "success", title: "Saved Trip.docx" });
    expect(toast.action?.label).toBe("Show in folder");
    toast.action?.run();
    await waitFor(() => expect(showDownload).toHaveBeenCalledWith("d1"));
    expect(useToasts.getState().toasts).toHaveLength(1);

    unmount();
    expect(stop).toHaveBeenCalled();
  });

  it("says so when the file has been moved since", async () => {
    showDownload.mockResolvedValue(false);
    renderHook(() => useSavedFiles());
    saved({ id: "d1", filename: "Trip.docx" });
    useToasts.getState().toasts[0].action?.run();

    await waitFor(() =>
      expect(useToasts.getState().toasts.at(-1)?.title).toBe("The file is no longer there"),
    );
  });

  it("does nothing in a browser", () => {
    delete window.flowDesktop;
    renderHook(() => useSavedFiles());
    expect(useToasts.getState().toasts).toEqual([]);
  });
});
