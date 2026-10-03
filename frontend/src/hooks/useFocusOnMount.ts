import { useCallback } from "react";

/** Focus a newly mounted control after an explicit user action opens its editor. */
export function useFocusOnMount<T extends HTMLElement>() {
  return useCallback((control: T | null) => {
    control?.focus();
  }, []);
}
