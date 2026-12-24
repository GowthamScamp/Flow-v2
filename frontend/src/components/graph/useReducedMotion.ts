import { useEffect, useState } from "react";
import { useMediaQuery } from "../../hooks/useMediaQuery";

const chosenInFlow = () => document.documentElement.classList.contains("reduced-motion");

/**
 * Whether movement is unwanted: by the system's setting, or by Flow's own
 * "Reduce motion" (Settings, Appearance), which is a class on the page. The
 * stylesheet covers what CSS moves; a canvas has to ask.
 */
export function useReducedMotion(): boolean {
  const bySystem = useMediaQuery("(prefers-reduced-motion: reduce)");
  const [inFlow, setInFlow] = useState(chosenInFlow);
  useEffect(() => {
    const observer = new MutationObserver(() => setInFlow(chosenInFlow()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    setInFlow(chosenInFlow());
    return () => observer.disconnect();
  }, []);
  return bySystem || inFlow;
}
