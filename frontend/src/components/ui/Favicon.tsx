import { useEffect, useState } from "react";
import { Globe } from "lucide-react";
import { backend } from "../../api/client";

/** A site's icon, fetched through the backend (which caches it), or a globe. */
export function Favicon({ host, size = 14 }: { host: string; size?: number }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    void backend.favicon(host).then((value) => {
      if (active) setSrc(value);
    });
    return () => {
      active = false;
    };
  }, [host]);
  return src ? (
    <img className="site-favicon" src={src} alt="" width={size} height={size} />
  ) : (
    <Globe className="site-favicon" aria-hidden size={size} />
  );
}
