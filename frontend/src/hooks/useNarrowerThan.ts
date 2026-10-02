import { useEffect, useState, type RefObject } from "react";

/**
 * Whether an element is currently narrower than `rem` root-font units.
 *
 * For layouts a stylesheet cannot switch: a component that sets its own inline
 * direction (react-resizable-panels does) outranks any container query, so
 * the component has to know its width itself. Measured in rem so it tracks the
 * same tier as the `@container artifact` rules as the font scale changes.
 */
export function useNarrowerThan(ref: RefObject<HTMLElement | null>, rem: number): boolean {
  const [narrow, setNarrow] = useState(false);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      const width = element.getBoundingClientRect().width;
      // Zero means not laid out yet (or a test DOM), not "narrow".
      if (width <= 0) return;
      const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      setNarrow(width < rem * root);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref, rem]);

  return narrow;
}
