/// <reference lib="webworker" />
import { computeLayout, type LayoutRequest } from "./codeGraphLayout";

/**
 * Runs one layout off the UI thread. Each request carries an id so the map
 * ignores an answer to a request it has since replaced.
 */
self.onmessage = (event: MessageEvent<{ id: number; request: LayoutRequest }>) => {
  const { id, request } = event.data;
  try {
    self.postMessage({ id, positions: computeLayout(request) });
  } catch (error) {
    self.postMessage({ id, error: error instanceof Error ? error.message : String(error) });
  }
};
