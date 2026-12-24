import { useEffect, useState } from "react";
import type { Bootstrap } from "../../api/types";
import { useConfirm } from "../ConfirmDialog";
import { ToggleRow, type DraftProps } from "./rows";

/**
 * Desktop behaviour and diagnostics.
 *
 * Both nav entries rendered this whole component, so "Diagnostics" opened on
 * window preferences and never showed the backend health or version it
 * promised. `view` picks the half each entry is about; omitted, both render.
 */
export function DesktopSection({
  bootstrap,
  draft,
  setDraft,
  view,
}: DraftProps & { bootstrap: Bootstrap; view?: "desktop" | "diagnostics" }) {
  const showDesktop = view !== "diagnostics";
  const showDiagnostics = view !== "desktop";
  const bridge = window.flowDesktop;
  const launchAtStartupSupported = bridge?.platform === "win32" || bridge?.platform === "darwin";
  const [diagnostics, setDiagnostics] = useState<FlowDesktopDiagnostics | null>(null);
  const [status, setStatus] = useState("");
  /** Why the data folder did not open; on the other half of this page. */
  const [folderStatus, setFolderStatus] = useState("");
  const [busy, setBusy] = useState(false);
  /** Bumped by a restart, so the health line is read again. */
  const [restarts, setRestarts] = useState(0);
  const confirm = useConfirm();

  async function collectDiagnostics() {
    if (!bridge) return;
    setBusy(true);
    setStatus("Collecting diagnostics…");
    try {
      setDiagnostics(await bridge.getDiagnostics());
      setStatus("Diagnostics collected.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function openLogs() {
    if (!bridge) return;
    setBusy(true);
    try {
      await bridge.openLogs();
      setStatus("Opened the backend log location.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function openDataFolder() {
    if (!bridge?.openFolder) return;
    setFolderStatus("");
    try {
      if (await bridge.openFolder("data")) return;
      setFolderStatus("The folder could not be opened.");
    } catch (error) {
      setFolderStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function exportDiagnostics() {
    if (!bridge) return;
    setBusy(true);
    setStatus("Exporting redacted diagnostics…");
    try {
      const result = await bridge.exportDiagnostics();
      setStatus(result.saved ? "Diagnostics saved." : "Diagnostics export cancelled.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Diagnostics export failed.");
    } finally {
      setBusy(false);
    }
  }

  async function restartBackend() {
    if (!bridge) return;
    if (
      !(await confirm({
        title: "Restart Flow's backend?",
        body: "Anything running is stopped, in every task and session. Your tasks and settings stay.",
        confirmLabel: "Restart",
        tone: "danger",
      }))
    ) {
      return;
    }
    setBusy(true);
    setStatus("Restarting the local backend…");
    try {
      await bridge.restartBackend();
      setStatus("Local backend restarted.");
      setRestarts((count) => count + 1);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  const security = bootstrap.security;
  const patch = (next: Partial<typeof draft.desktop>) =>
    setDraft({ ...draft, desktop: { ...draft.desktop, ...next } });

  return (
    <div className="settings-stack">
      {showDiagnostics && (
        <>
          <BackendHealth key={restarts} />
          <div className="safety-callout">
            <strong>Where API keys are kept</strong>
            <p>
              {security.credential_store_durable
                ? `In this computer's credential store (${security.credential_store.replaceAll("_", " ")}).`
                : "In memory, until Flow closes: this computer has no credential store Flow can use. Enter them again next time."}
              {security.authenticated_transport
                ? " Only this window can talk to the backend."
                : " Development mode: the backend answers without a token."}
            </p>
          </div>
        </>
      )}

      {showDesktop && (
        <>
          {launchAtStartupSupported ? (
            <ToggleRow
              label="Launch on startup"
              checked={draft.desktop.launch_on_startup}
              onChange={(launch_on_startup) => patch({ launch_on_startup })}
            />
          ) : (
            <p className="inline-status">
              Launch on startup is unavailable on Linux and in browser development mode.
            </p>
          )}
          <ToggleRow
            label="Reopen the window at its last size and place"
            checked={draft.desktop.restore_window}
            onChange={(restore_window) => patch({ restore_window })}
          />
          <ToggleRow
            label="Open logs when startup fails"
            checked={draft.desktop.open_logs_on_error}
            onChange={(open_logs_on_error) => patch({ open_logs_on_error })}
          />
          <ToggleRow
            label="Notify me when Flow needs me, or a long run ends"
            checked={draft.desktop.notify_when_done}
            onChange={(notify_when_done) => patch({ notify_when_done })}
          />
          <p className="settings-hint">
            While Flow is in the background: when a task is waiting for your answer, and when a run
            of a minute or more finishes or fails. Click one to open its task.
          </p>
          {bridge?.openFolder && (
            <div className="settings-subsection">
              <div className="settings-subsection-heading">
                <div>
                  <strong>Flow&apos;s data folder</strong>
                  <p>
                    Your tasks and settings are kept there. Close Flow before you copy the folder or
                    change anything in it.
                  </p>
                </div>
                <button
                  type="button"
                  className="secondary-action"
                  onClick={() => void openDataFolder()}
                >
                  Open Flow&apos;s data folder
                </button>
              </div>
              {folderStatus && (
                <p className="inline-status error" role="status">
                  {folderStatus}
                </p>
              )}
            </div>
          )}
        </>
      )}

      {showDiagnostics && (
        <>
          <div className="diagnostic-actions">
            <button disabled={!bridge || busy} onClick={() => void restartBackend()}>
              Restart backend
            </button>
            <button disabled={!bridge || busy} onClick={() => void openLogs()}>
              Open logs
            </button>
            <button disabled={!bridge || busy} onClick={() => void collectDiagnostics()}>
              Collect diagnostics
            </button>
            <button disabled={!bridge || busy} onClick={() => void exportDiagnostics()}>
              Export diagnostics
            </button>
          </div>

          {status && (
            <p className="inline-status" role="status">
              {status}
            </p>
          )}

          {diagnostics && <DiagnosticsReport report={diagnostics} />}
        </>
      )}

      {!bridge && (
        <p className="inline-status">
          Desktop controls are unavailable in browser development mode.
        </p>
      )}
    </div>
  );
}

interface HealthReport {
  status?: string;
  version?: string;
  adapters?: Record<string, string>;
  sandbox?: string;
}

/** What the backend says about itself, read when the section opens. */
function BackendHealth() {
  const [health, setHealth] = useState<HealthReport | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void fetch("/health", { cache: "no-store", headers: { accept: "application/json" } })
      .then(async (response) => {
        if (!response.ok) throw new Error(String(response.status));
        return (await response.json()) as HealthReport;
      })
      .then((value) => {
        if (!cancelled) setHealth(value);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="safety-callout">
      <strong>Local backend</strong>
      <p role="status">
        {failed
          ? "The backend did not answer its health check."
          : health === null
            ? "Checking…"
            : `${health.status === "ok" ? "Running" : "Degraded"}${
                health.version ? ` · version ${health.version}` : ""
              }`}
      </p>
    </div>
  );
}

/**
 * The collected diagnostics, as labelled rows.
 *
 * This was a raw `JSON.stringify(..., null, 2)` dump, which asked the reader to
 * parse a nested object to find the log path or the backend port -- the two
 * things anyone opens this panel for.
 */
function DiagnosticsReport({ report }: { report: FlowDesktopDiagnostics }) {
  const rows: [string, string][] = [
    ["Flow", report.desktopVersion],
    ["Electron", report.electronVersion],
    ["Platform", report.platform],
    ["Build", report.packaged ? "packaged" : "development checkout"],
    ["Backend", report.backendOrigin ?? "not running"],
    ["Backend PID", report.backendPid === null ? "none" : String(report.backendPid)],
    ["Log file", report.logFile],
  ];

  return (
    <dl className="diagnostics-report">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className="mono">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
