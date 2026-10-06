import type { PropsWithChildren } from "react";
import { ErrorBoundary } from "./ErrorBoundary";

/**
 * Application-scoped providers.
 *
 * Server data is read through the small stores in `store/` (bootstrap, runs,
 * session); a query cache was mounted here once but never used, so it is gone.
 */
export function AppProviders({ children }: PropsWithChildren) {
  return <ErrorBoundary>{children}</ErrorBoundary>;
}
