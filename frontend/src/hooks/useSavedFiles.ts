import { useEffect } from "react";
import { toast } from "../store/toasts";

/** Long enough to reach for the button after looking for the file. */
const SAVED_TOAST_MS = 15_000;

/**
 * Says where a saved file went: an export or a download that reached the disk
 * gets a toast with "Show in folder". The desktop shell knows the path and
 * keeps it; this window has only the id it was announced with. In a browser
 * there is no shell, and the browser shows its own downloads.
 */
export function useSavedFiles(): void {
  useEffect(
    () =>
      window.flowDesktop?.onDownloadDone?.(({ id, filename }) => {
        const show = window.flowDesktop?.showDownload;
        const gone = () =>
          toast({
            level: "warning",
            title: "The file is no longer there",
            message: `${filename} was moved or deleted.`,
          });
        toast({
          level: "success",
          title: `Saved ${filename}`,
          timeoutMs: SAVED_TOAST_MS,
          ...(show
            ? {
                action: {
                  label: "Show in folder",
                  run: () =>
                    void show(id).then((shown) => {
                      if (!shown) gone();
                    }, gone),
                },
              }
            : {}),
        });
      }),
    [],
  );
}
