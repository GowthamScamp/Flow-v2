import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

class TestResizeObserver implements ResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

globalThis.ResizeObserver = TestResizeObserver;
Element.prototype.scrollIntoView = () => {};

// jsdom does not implement matchMedia at all — it is absent, not stubbed — so
// anything reading the colour-scheme preference or a responsive breakpoint
// throws on mount. Report "no preference" and never match, which is the state
// tests should default to; a test that cares about the other branch overrides
// this itself.
if (!window.matchMedia) {
  window.matchMedia = (query: string): MediaQueryList =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}

// jsdom ships no canvas implementation: `getContext` exists but throws a
// "not implemented" through the virtual console on every call, which buries the
// real test output in stack traces. Returning null is what a context-less
// environment should report, and it is the branch the code map is written to
// survive — so this both quiets the noise and exercises the guard.
HTMLCanvasElement.prototype.getContext = () => null;

afterEach(() => {
  cleanup();
  localStorage.clear();
});
