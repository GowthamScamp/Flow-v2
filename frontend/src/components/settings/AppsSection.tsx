import { useCallback, useEffect, useState } from "react";
import { AppWindow, FolderClosed, ShieldBan, ShieldQuestion } from "lucide-react";
import { backend } from "../../api/client";
import type { AccessGrant, AppsSettings, Blocklist } from "../../api/types";
import { EmptyState, ErrorState, Skeleton } from "../ui/StateViews";
import { ToggleRow, type DraftProps } from "./rows";

/** What each kept level lets Flow do, in the words the approval card uses. */
export const GRANT_LEVEL_LABEL: Record<AccessGrant["level"], string> = {
  look: "Look",
  act: "Look and act",
  read: "Read",
  edit: "Read and edit",
  edit_commands: "Edit and run commands",
};

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * Settings → Access → Apps and Access → Browser: whether Flow may use the
 * apps on this computer and its own browser, the grants kept with "Always",
 * and the apps Flow never uses whatever is granted. `view` picks the page.
 */
export function AppsSection({ draft, setDraft, view }: DraftProps & { view: "apps" | "browser" }) {
  const apps = draft.apps;
  const patch = (next: Partial<AppsSettings>) =>
    setDraft({ ...draft, apps: { ...draft.apps, ...next } });

  if (view === "browser") {
    return (
      <div className="settings-stack">
        <ToggleRow
          label="Let Flow use its own browser"
          checked={apps.browser}
          onChange={(browser) => patch({ browser })}
        />
        <p className="settings-hint">
          Flow browses in its own Microsoft Edge profile, kept apart from yours: none of your
          sign-ins, cookies, saved passwords or history are in it. When a site asks you to sign in,
          Flow stops and hands the page to you (Take over).
        </p>
      </div>
    );
  }

  return (
    <div className="settings-stack">
      <ToggleRow
        label="Let Flow use the apps on this computer"
        checked={apps.computer_use}
        onChange={(computer_use) => patch({ computer_use })}
      />
      <p className="settings-hint">
        Flow can look at a window and click, type and press keys in it when a task needs that. It
        asks before it uses each app, and the stop key stops it at once. Windows only; off until you
        turn it on.
      </p>
      <ToggleRow
        label="Send screenshots to a cloud model"
        checked={apps.cloud_screenshots}
        onChange={(cloud_screenshots) => patch({ cloud_screenshots })}
      />
      <p className="settings-hint">
        With a cloud model, what Flow sees on your screen goes to that provider. With a model on
        this device, screenshots never leave it. Off until you agree.
      </p>
      <KeptGrants />
      <BlockedApps />
    </div>
  );
}

/** The grants kept with "Always", each with a way to take it back. */
export function KeptGrants() {
  const [grants, setGrants] = useState<AccessGrant[] | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError("");
    try {
      setGrants(await backend.accessGrants());
    } catch (cause) {
      setError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(grant: AccessGrant) {
    setBusy(grant.id);
    try {
      await backend.revokeAccessGrant(grant.id);
      setStatus(`${grantName(grant)}: removed. The next step that needs it asks again.`);
      await load();
    } catch (cause) {
      setStatus(`Could not remove it: ${errorText(cause)}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="settings-subsection" aria-labelledby="kept-grants">
      <div className="settings-subsection-heading">
        <div>
          <strong id="kept-grants">Kept grants</strong>
          <p>What you allowed with “Always”. Everything else is asked for each task.</p>
        </div>
      </div>
      {error ? (
        <ErrorState
          title="Could not load the kept grants"
          detail={error}
          onRetry={() => void load()}
        />
      ) : grants === null ? (
        <Skeleton rows={2} label="Loading the kept grants" />
      ) : grants.length === 0 ? (
        <EmptyState
          title="Nothing kept yet"
          detail="When you choose Always on an approval, it is listed here."
        />
      ) : (
        <ul className="access-list">
          {grants.map((grant) => (
            <li key={grant.id} className="access-item">
              {grant.kind === "app" ? (
                <AppWindow aria-hidden size={16} />
              ) : (
                <FolderClosed aria-hidden size={16} />
              )}
              <span className="access-item-text">
                <strong>{grantName(grant)}</strong>
                <small>
                  {grant.kind === "app" ? "App" : "Folder"} · {GRANT_LEVEL_LABEL[grant.level]}
                </small>
                {grant.display_name && grant.display_name !== grant.target && (
                  <code>{grant.target}</code>
                )}
              </span>
              <button
                type="button"
                className="danger-link"
                disabled={busy === grant.id}
                onClick={() => void revoke(grant)}
                aria-label={`Remove ${grantName(grant)}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {status && (
        <p className="inline-status" role="status">
          {status}
        </p>
      )}
    </section>
  );
}

function grantName(grant: AccessGrant): string {
  return grant.display_name || grant.target;
}

/** The built-in list: apps Flow refuses, or asks about every time. Read-only. */
export function BlockedApps() {
  const [blocklist, setBlocklist] = useState<Blocklist | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setBlocklist(await backend.accessBlocklist());
    } catch (cause) {
      setError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="settings-subsection" aria-labelledby="blocked-apps">
      <div className="settings-subsection-heading">
        <div>
          <strong id="blocked-apps">Apps Flow will not use</strong>
          <p>Built in, and the same for everyone: no grant changes these.</p>
        </div>
      </div>
      {error ? (
        <ErrorState title="Could not load the list" detail={error} onRetry={() => void load()} />
      ) : blocklist === null ? (
        <Skeleton rows={3} label="Loading the list" />
      ) : (
        <>
          <ul className="access-list">
            {blocklist.rules.map((rule) => (
              <li key={rule.kind} className="access-item">
                {rule.level === "refuse" ? (
                  <ShieldBan aria-hidden size={16} />
                ) : (
                  <ShieldQuestion aria-hidden size={16} />
                )}
                <span className="access-item-text">
                  <strong>
                    {kindLabel(rule.kind)} · {rule.level === "refuse" ? "Never" : "Asks every time"}
                  </strong>
                  <small>{rule.reason}</small>
                  {rule.names.length > 0 && <small>{rule.names.join(", ")}</small>}
                </span>
              </li>
            ))}
          </ul>
          {blocklist.always_refused.length > 0 && (
            <p className="settings-hint">Always refused: {blocklist.always_refused.join(", ")}.</p>
          )}
        </>
      )}
    </section>
  );
}

function kindLabel(kind: string): string {
  const words = kind.replace(/[_-]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : kind;
}
