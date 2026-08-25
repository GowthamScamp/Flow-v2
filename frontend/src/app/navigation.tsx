import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export interface NavigationLocation {
  pathname: string;
  search: string;
  hash: string;
}

export type Navigate = (to: string, options?: { replace?: boolean }) => void;

interface NavigationValue {
  location: NavigationLocation;
  navigate: Navigate;
}

const NavigationContext = createContext<NavigationValue | null>(null);

function browserLocation(): NavigationLocation {
  return {
    pathname: window.location.pathname || "/",
    search: window.location.search,
    hash: window.location.hash,
  };
}

function sameOriginTarget(to: string): URL {
  const target = new URL(to, window.location.href);
  if (target.origin !== window.location.origin) {
    throw new Error("open Friday navigation is restricted to the local application origin");
  }
  return target;
}

/** Minimal browser router for open Friday's small route state machine. */
export function BrowserNavigationProvider({ children }: { children: ReactNode }) {
  const [location, setLocation] = useState(browserLocation);
  useEffect(() => {
    const onPopState = () => setLocation(browserLocation());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  const navigate = useCallback<Navigate>((to, options) => {
    const target = sameOriginTarget(to);
    const next = `${target.pathname}${target.search}${target.hash}`;
    if (options?.replace) window.history.replaceState(null, "", next);
    else window.history.pushState(null, "", next);
    setLocation(browserLocation());
  }, []);
  const value = useMemo(() => ({ location, navigate }), [location, navigate]);
  return <NavigationContext.Provider value={value}>{children}</NavigationContext.Provider>;
}

/** In-memory variant used by component tests without mutating browser history. */
export function MemoryNavigationProvider({
  initialPath = "/",
  children,
}: {
  initialPath?: string;
  children: ReactNode;
}) {
  const parse = useCallback((value: string): NavigationLocation => {
    const target = new URL(value, "http://open-friday.local");
    return { pathname: target.pathname, search: target.search, hash: target.hash };
  }, []);
  const [location, setLocation] = useState(() => parse(initialPath));
  const navigate = useCallback<Navigate>((to) => setLocation(parse(to)), [parse]);
  const value = useMemo(() => ({ location, navigate }), [location, navigate]);
  return <NavigationContext.Provider value={value}>{children}</NavigationContext.Provider>;
}

export function useLocation(): NavigationLocation {
  const value = useContext(NavigationContext);
  if (!value) throw new Error("useLocation must be used inside a navigation provider");
  return value.location;
}

export function useNavigate(): Navigate {
  const value = useContext(NavigationContext);
  if (!value) throw new Error("useNavigate must be used inside a navigation provider");
  return value.navigate;
}
