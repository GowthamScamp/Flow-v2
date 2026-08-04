import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { useState, type PropsWithChildren } from "react";
import { ErrorBoundary } from "./ErrorBoundary";

/**
 * Application-scoped providers.
 *
 * Server-owned data belongs in TanStack Query while active run state remains in
 * the realtime Zustand store. Keeping those concerns separate prevents profile
 * and workspace mutations from requiring a full bootstrap refresh.
 */
export function AppProviders({ children }: PropsWithChildren) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 15_000,
            gcTime: 10 * 60_000,
            retry: (attempt, error) => {
              if (error instanceof Error && /401|403|404/.test(error.message)) return false;
              return attempt < 2;
            },
            refetchOnWindowFocus: false,
          },
          mutations: { retry: false },
        },
      })
  );

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <Tooltip.Provider delayDuration={450} skipDelayDuration={200}>
          {children}
        </Tooltip.Provider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
