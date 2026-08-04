import { Moon, Sun, SunMoon } from "lucide-react";
import { useTheme, type Theme } from "../store/theme";

const OPTIONS: { id: Theme; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: SunMoon },
];

/** A three-way light / dark / system switch. */
export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const theme = useTheme((s) => s.theme);
  const setTheme = useTheme((s) => s.setTheme);

  if (compact) {
    const next: Theme = theme === "dark" ? "light" : "dark";
    const Icon = theme === "dark" ? Sun : Moon;
    return (
      <button
        className="icon-button"
        onClick={() => setTheme(next)}
        title={`Switch to ${next} theme`}
        aria-label={`Switch to ${next} theme`}
      >
        <Icon aria-hidden size={15} />
      </button>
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
