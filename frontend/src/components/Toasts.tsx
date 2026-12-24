import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { useSession } from "../store/session";
import { useToasts, type Toast } from "../store/toasts";

const AUTO_DISMISS_MS = 8_000;

/**
 * The session store's notification feed and client toasts, as one stack.
 * Info/warning toasts auto-expire; errors stay until dismissed.
 */
export function Toasts() {
  const notifications = useSession((s) => s.notifications);
  const dismiss = useSession((s) => s.dismissNotification);
  const toasts = useToasts((s) => s.toasts);
  const timers = useRef(new Map<string, number>());

  useEffect(() => {
    const active = new Set<string>();
    notifications.forEach((item) => {
      const key = `${item.level}:${item.title}:${item.message}`;
      active.add(key);
      if (item.level !== "error" && !timers.current.has(key)) {
        timers.current.set(
          key,
          window.setTimeout(() => {
            timers.current.delete(key);
            const state = useSession.getState();
            const current = state.notifications.findIndex(
              (n) => `${n.level}:${n.title}:${n.message}` === key,
            );
            if (current >= 0) state.dismissNotification(current);
          }, AUTO_DISMISS_MS),
        );
      }
    });
    for (const [key, timer] of timers.current) {
      if (!active.has(key)) {
        window.clearTimeout(timer);
        timers.current.delete(key);
      }
    }
  }, [notifications]);

  useEffect(() => {
    const held = timers.current;
    return () => {
      for (const timer of held.values()) window.clearTimeout(timer);
      held.clear();
    };
  }, []);

  // Drawn also when empty: a screen reader announces what is added to a live
  // region it already knows, and often misses one that arrives with its text.
  return (
    <div className="toast-stack" role="region" aria-live="polite" aria-label="Notifications">
      {notifications.map((item, index) => (
        <div key={`${index}:${item.title}:${item.message}`} className={`toast toast-${item.level}`}>
          <ToastIcon level={item.level} />
          <span className="toast-text">
            <strong>{item.title}</strong>
            <span>{item.message}</span>
          </span>
          <button
            type="button"
            className="toast-dismiss"
            aria-label={`Dismiss: ${item.title}`}
            onClick={() => dismiss(index)}
          >
            <X size={13} aria-hidden />
          </button>
        </div>
      ))}
      {toasts.map((item) => (
        <ClientToast key={item.id} toast={item} />
      ))}
    </div>
  );
}

function ClientToast({ toast }: { toast: Toast }) {
  const dismiss = useToasts((s) => s.dismiss);
  // Its time stands still while the pointer or the keyboard is on it: an Undo
  // or an Open must not disappear from under a hand already reaching for it.
  const [held, setHeld] = useState(false);
  useEffect(() => {
    const timeout = toast.timeoutMs ?? (toast.level === "error" ? 0 : AUTO_DISMISS_MS);
    if (!timeout || held) return;
    const timer = window.setTimeout(() => dismiss(toast.id), timeout);
    return () => window.clearTimeout(timer);
  }, [dismiss, held, toast.id, toast.level, toast.timeoutMs]);
  return (
    <div
      className={`toast toast-${toast.level === "success" ? "info" : toast.level}`}
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      <ToastIcon level={toast.level} />
      <span className="toast-text">
        <strong>{toast.title}</strong>
        {toast.message && <span>{toast.message}</span>}
      </span>
      {toast.action && (
        <button
          type="button"
          className="toast-action"
          onClick={() => {
            toast.action?.run();
            dismiss(toast.id);
          }}
        >
          {toast.action.label}
        </button>
      )}
      <button
        type="button"
        className="toast-dismiss"
        aria-label={`Dismiss: ${toast.title}`}
        onClick={() => dismiss(toast.id)}
      >
        <X size={13} aria-hidden />
      </button>
    </div>
  );
}

function ToastIcon({ level }: { level: string }) {
  return (
    <span className="toast-icon" aria-hidden>
      {level === "error" ? (
        <XCircle size={15} />
      ) : level === "warning" ? (
        <AlertTriangle size={15} />
      ) : level === "success" ? (
        <CheckCircle2 size={15} />
      ) : (
        <Info size={15} />
      )}
    </span>
  );
}
