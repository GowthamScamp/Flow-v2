import { useEffect, useState } from "react";
import { authToken } from "../api/client";

/** Where an attachment's bytes are served (GET, bearer token). */
export function attachmentContentPath(id: string): string {
  return `/api/v1/attachments/${encodeURIComponent(id)}/content`;
}

/**
 * An attachment's image as an object URL, or null until it has loaded (or when
 * `id` is null). `<img src>` cannot carry the bearer token, so the bytes are
 * fetched here and the URL is revoked when the component lets go of it.
 */
export function useAttachmentImageUrl(id: string | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    setUrl(null);
    if (!id) return;
    let current = true;
    let objectUrl: string | null = null;
    void (async () => {
      const token = await authToken();
      const response = await fetch(attachmentContentPath(id), {
        headers: token ? { authorization: `Bearer ${token}` } : {},
        cache: "force-cache",
      });
      if (!response.ok || !current) return;
      objectUrl = URL.createObjectURL(await response.blob());
      if (current) setUrl(objectUrl);
      else URL.revokeObjectURL(objectUrl);
    })().catch(() => undefined);
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id]);
  return url;
}
