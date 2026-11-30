import { Braces, Briefcase, type LucideIcon } from "lucide-react";
import { useNavigate } from "../app/navigation";
import { flushScroll, modeRoute, type AppMode } from "../lib/modeMemory";

const ITEMS: { id: AppMode; label: string; icon: LucideIcon; key: string }[] = [
  { id: "work", label: "Work", icon: Briefcase, key: "1" },
  { id: "coding", label: "Code", icon: Braces, key: "2" },
];

/**
 * The mode Ctrl+1 (Work) or Ctrl+2 (Code) asks for, or null for any other key.
 *
 * The keys are handled once, app-wide (App.tsx): the switcher is drawn in
 * several places at once, and each copy listening would switch twice.
 */
export function modeShortcutTarget(event: KeyboardEvent): AppMode | null {
  if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return null;
  return ITEMS.find((item) => item.key === event.key)?.id ?? null;
}

/**
 * The two modes, Work and Code, available on every screen.
 *
 * Choosing a mode returns to the task that mode last showed (and its scroll
 * position), so moving Work → Code → Work never loses your place. Runs keep
 * going on the backend while you are elsewhere. `current` is null on the
 * landing, which belongs to neither.
 */
export function ModeSwitcher({
  current,
  variant = "bar",
}: {
  current: AppMode | null;
  variant?: "bar" | "sidebar";
}) {
  const navigate = useNavigate();
  return (
    <nav className={`mode-switcher mode-switcher-${variant}`} aria-label="Modes">
      {ITEMS.map((item) => {
        const Icon = item.icon;
        const active = item.id === current;
        return (
          <button
            key={item.id}
            type="button"
            className={active ? "active" : ""}
            aria-current={active ? "page" : undefined}
            aria-keyshortcuts={`Control+${item.key}`}
            title={`${item.label} (Ctrl+${item.key})`}
            onClick={() => {
              flushScroll();
              navigate(modeRoute(item.id));
            }}
          >
            <Icon aria-hidden size={14} />
            <span className="mode-switcher-label">{item.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
