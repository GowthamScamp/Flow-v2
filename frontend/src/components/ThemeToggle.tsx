import { Moon, Sun, SunMoon } from "lucide-react";
import { useApp } from "../store/app";
import { useTheme, type Theme } from "../store/theme";
import { Tip } from "./Tip";

const OPTIONS: { id: Theme; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: SunMoon },
];

/** A three-way light / dark / system switch. */
export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const theme = useTheme((s) => s.theme);
  const paintTheme = useTheme((s) => s.setTheme);
  const saveAppearance = useApp((s) => s.saveAppearance);

  // Paint locally *and* persist. Writing only the local store made this a
  // preview: App.tsx re-applies the persisted appearance on every bootstrap
  // revision, so the choice was silently undone on the next launch.
  function setTheme(next: Theme) {
    paintTheme(next);
    void saveAppearance({ theme: next });
  }

  if (compact) {
    // Cycles light → dark → system, so System is reachable from here too (B-027).
    const order: Theme[] = ["light", "dark", "system"];
    const next = order[(order.indexOf(theme) + 1) % order.length];
    const current = OPTIONS.find((option) => option.id === theme) ?? OPTIONS[2];
    const Icon = current.icon;
    const label = `Theme: ${current.label}. Switch to ${next}`;
    return (
      <Tip label={label}>
        <button className="icon-button" onClick={() => setTheme(next)} aria-label={label}>
          <Icon aria-hidden size={15} />
        </button>
      </Tip>
    );
  }

  return (
    <div className="theme-toggle" role="group" aria-label="Colour theme">
      {OPTIONS.map((option) => {
        const Icon = option.icon;
        return (
          <button
            key={option.id}
            onClick={() => setTheme(option.id)}
            title={option.label}
            aria-label={option.label}
            aria-pressed={theme === option.id}
            className={theme === option.id ? "active" : ""}
          >
            <Icon aria-hidden size={14} />
          </button>
        );
      })}
    </div>
  );
}
