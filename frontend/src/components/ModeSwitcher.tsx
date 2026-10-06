import { Braces, FlaskConical, Home, MessageCircle, type LucideIcon } from "lucide-react";
import { useNavigate } from "../app/navigation";
import { flushScroll, modeRoute, type AppMode } from "../lib/modeMemory";

const ITEMS: { id: AppMode | "home"; label: string; icon: LucideIcon }[] = [
  { id: "home", label: "Home", icon: Home },
  { id: "chat", label: "Chat", icon: MessageCircle },
  { id: "research", label: "Research", icon: FlaskConical },
  { id: "coding", label: "Code", icon: Braces },
];

/**
 * Home plus the three modes, available on every screen.
 *
 * Choosing a mode returns to the conversation that mode last showed (and its
 * scroll position), so moving Chat → Code → Chat never loses your place. Runs
 * keep going on the backend while you are elsewhere.
 */
export function ModeSwitcher({
  current,
  variant = "bar",
}: {
  current: AppMode | "home";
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
            title={item.label}
            onClick={() => {
              flushScroll();
              navigate(item.id === "home" ? "/" : modeRoute(item.id));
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
