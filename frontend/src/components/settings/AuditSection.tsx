import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { backend } from "../../api/client";

export function AuditSection() {
  const [entries, setEntries] = useState<Record<string, unknown>[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void backend
      .audit(200)
      .then((value) => {
        if (!cancelled) setEntries(value.entries);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;
        setEntries([]);
        setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const normalized = query.trim().toLowerCase();
  const filtered = (entries ?? []).filter((item) =>
    normalized ? JSON.stringify(item).toLowerCase().includes(normalized) : true
  );

  return (
    <div className="settings-stack">
      <label className="session-search" style={{ maxWidth: "24rem" }}>
        <Search aria-hidden size={14} />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Filter audited actions"
          aria-label="Filter audited actions"
        />
      </label>
      {error && <p className="inline-status error">{error}</p>}
      {entries === null ? (
        <p className="empty-sidebar">Loading audit…</p>
      ) : filtered.length ? (
        <div>
          {filtered.map((item, index) => (
            <div className="audit-entry" key={String(item.ts ?? index)}>
              <strong>{String(item.event ?? "event")}</strong>
              <small>
                {Number(item.ts)
                  ? new Date(Number(item.ts) * 1000).toLocaleString()
                  : "unknown time"}
              </small>
            </div>
          ))}
        </div>
      ) : (
        <p className="empty-sidebar">
          {query ? "No audited actions match this filter." : "No audited actions yet."}
        </p>
      )}
    </div>
  );
}
