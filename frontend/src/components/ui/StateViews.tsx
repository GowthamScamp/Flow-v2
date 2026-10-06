import type { ReactNode } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

/** Placeholder bars shown while a list or panel loads. */
export function Skeleton({ rows = 3, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div className="ui-skeleton" role="status" aria-busy="true" aria-label={label}>
      {Array.from({ length: rows }, (_, index) => (
        <span key={index} className="ui-skeleton-row" aria-hidden />
      ))}
    </div>
  );
}

/** Nothing to show yet — and what to do about it. */
export function EmptyState({
  title,
  detail,
  action,
}: {
  title: string;
  detail?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="ui-empty hub-empty">
      <strong>{title}</strong>
      {detail && <span>{detail}</span>}
      {action}
    </div>
  );
}

/** Something failed to load: say what happened and offer the retry. */
export function ErrorState({
  title = "Could not load this",
  detail,
  onRetry,
}: {
  title?: string;
  detail?: ReactNode;
  onRetry?: () => void;
}) {
  return (
    <div className="ui-error" role="alert">
      <AlertTriangle aria-hidden size={15} />
      <span>
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
      {onRetry && (
        <button type="button" className="quiet-action" onClick={onRetry}>
          <RefreshCw aria-hidden size={12} />
          Retry
        </button>
      )}
    </div>
  );
}
