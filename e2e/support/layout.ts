import type { Page } from "@playwright/test";

/**
 * Regions made to scroll sideways: wide code, tables, tab strips. What is past
 * their edge is a scroll away. Any other box that scrolls does so downwards, and
 * something wider than it is as good as cut off.
 */
const SIDEWAYS = [
  "pre",
  ".markdown-table-scroll",
  ".katex-display",
  ".mermaid-diagram",
  ".cm-scroller",
  ".diff-unified",
  ".diff-split",
  ".diff-pair code",
  ".checkpoint-diff",
  ".canvas-diff",
  ".source-document",
  ".editor-tabs",
  ".artifact-tab-list",
  ".research-toolbar",
  ".usage-research",
  ".image-lightbox-frame",
  ".file-explorer",
  // Below 820px. What must stay in view there is checked by name.
  ".topbar",
].join(", ");

/**
 * Controls and text that the window, or a box around them, cuts off at the side
 * with no way to reach the rest; at most `limit`, for a message that can be read.
 *
 * Every box that hides its overflow counts, the app shell first: it is as wide as
 * the window, so whatever sticks out of the window is cut off there. Not counted
 * is what is cut on purpose: a name that ends in "…", a panel folded away.
 */
export function cutOff(page: Page, limit = 8): Promise<string[]> {
  return page.evaluate(
    ({ sideways, limit }) => {
      const WHOLE =
        "button, a[href], input, select, textarea, [role='button'], [role='tab'], img, canvas";
      const found: string[] = [];
      const root = document.documentElement;
      if (root.scrollWidth > window.innerWidth + 1) {
        found.push(`the page is ${root.scrollWidth}px wide`);
      }
      const describe = (element: Element) =>
        element.tagName.toLowerCase() +
        Array.from(element.classList)
          .slice(0, 2)
          .map((item) => `.${item}`)
          .join("");

      /** How far `element` may reach, and what stops it; null where that is on purpose. */
      const edges = (element: Element, itself: boolean) => {
        let left = 0;
        let right = window.innerWidth;
        let by = "the window";
        let position = getComputedStyle(element).position;
        for (let box = itself ? element : element.parentElement; box && box !== root;) {
          const style = getComputedStyle(box);
          if (box !== element && position === "fixed") break;
          // An absolute box is cut only by the box it is placed in, and those around that one.
          const passes =
            box !== element &&
            position === "absolute" &&
            style.position === "static" &&
            style.transform === "none";
          if (!passes) {
            if (style.overflowX !== "visible") {
              const area = box.getBoundingClientRect();
              if (style.textOverflow === "ellipsis" || style.webkitLineClamp !== "none")
                return null;
              if (area.width <= 2 || area.height <= 2) return null;
              if (/(auto|scroll)/.test(style.overflowX) && box.matches(sideways)) return null;
              if (area.left > left) left = area.left;
              if (area.right < right) {
                right = area.right;
                by = describe(box);
              }
            }
            position = style.position;
          }
          box = box.parentElement;
        }
        return { left, right, by };
      };

      for (const element of Array.from(document.body.querySelectorAll<HTMLElement>("*"))) {
        if (found.length >= limit) break;
        if (!(element instanceof HTMLElement)) continue;
        const control = element.matches(WHOLE);
        const words = Array.from(element.childNodes).filter(
          (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? "").trim() !== "",
        );
        if (!control && words.length === 0) continue;
        if (element.closest("[aria-hidden='true'], [inert]")) continue;
        if (!element.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
        let box = element.getBoundingClientRect();
        if (!control) {
          // The words, not their box: a wide box around a short text cuts nothing.
          const range = document.createRange();
          range.setStartBefore(words[0]);
          range.setEndAfter(words[words.length - 1]);
          box = range.getBoundingClientRect();
        }
        if (box.width <= 2 || box.height <= 2) continue;
        const room = edges(element, !control);
        if (!room || (box.left >= room.left - 2 && box.right <= room.right + 2)) continue;
        const name = (element.getAttribute("aria-label") || element.textContent || "").trim();
        found.push(
          `${describe(element)} "${name.slice(0, 40)}" spans ${Math.round(box.left)}-${Math.round(box.right)}, ` +
            `cut to ${Math.round(room.left)}-${Math.round(room.right)} by ${room.by}`,
        );
      }
      return found;
    },
    { sideways: SIDEWAYS, limit },
  );
}
