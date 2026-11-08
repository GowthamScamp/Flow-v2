import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { useScrollGutter } from "./useScrollGutter";

function Harness({ width, client }: { width: number; client: number }) {
  const host = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  useScrollGutter(scroller, host);
  return (
    <div ref={host} data-testid="host">
      <div
        ref={(element) => {
          if (element) {
            Object.defineProperty(element, "offsetWidth", { value: width, configurable: true });
            Object.defineProperty(element, "clientWidth", { value: client, configurable: true });
          }
          scroller.current = element;
        }}
      />
    </div>
  );
}

afterEach(() => vi.unstubAllGlobals());

test("publishes one side's gutter for the chat box to match", () => {
  const { getByTestId } = render(<Harness width={1000} client={984} />);
  expect(getByTestId("host").style.getPropertyValue("--scroll-gutter")).toBe("8px");
});

test("an overlay scrollbar takes no room, so the chat box adds none", () => {
  const { getByTestId } = render(<Harness width={1000} client={1000} />);
  expect(getByTestId("host").style.getPropertyValue("--scroll-gutter")).toBe("0px");
});

test("measures again when the scroller is resized", () => {
  const callbacks: (() => void)[] = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        callbacks.push(callback);
      }
      observe() {}
      disconnect() {}
    },
  );
  const { getByTestId } = render(<Harness width={1000} client={984} />);
  const scroller = getByTestId("host").firstElementChild as HTMLElement;
  Object.defineProperty(scroller, "clientWidth", { value: 970, configurable: true });
  callbacks.forEach((callback) => callback());
  expect(getByTestId("host").style.getPropertyValue("--scroll-gutter")).toBe("15px");
});

test("the transcript reserves both gutters and the chat box adds the same", () => {
  const css = readFileSync(join(process.cwd(), "src", "styles", "chat.css"), "utf8");
  const scroll = css.slice(css.indexOf(".conversation-scroll {"));
  expect(scroll.slice(0, scroll.indexOf("}"))).toContain("scrollbar-gutter: stable both-edges;");
  const composer = css.slice(css.indexOf("\n.composer {"));
  expect(composer.slice(0, composer.indexOf("}"))).toContain(
    "calc(clamp(16px, 3vw, 32px) + var(--scroll-gutter, 0px))",
  );
});
