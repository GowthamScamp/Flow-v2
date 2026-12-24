import { Check } from "lucide-react";
import {
  configuredShortcut,
  shortcutError,
  SHORTCUT_DEFINITIONS,
  type ShortcutAction,
} from "../../lib/shortcuts";
import { THEME_ACCENTS, THEME_FAMILIES, useTheme } from "../../store/theme";
import type { AppSettings } from "../../api/types";
import { SelectRow, TextRow, ToggleRow, type DraftProps } from "./rows";
import { StopKeyRow } from "./StopKeyRow";

/** The text sizes offered, in percent of the normal one. */
const TEXT_SIZES = [80, 90, 100, 110, 125, 150, 175, 200];

export function ThemePalettePicker({ draft, setDraft }: DraftProps) {
  const setFamily = useTheme((state) => state.setFamily);
  const setAccent = useTheme((state) => state.setAccent);
  const family = draft.appearance.theme_family;
  const accent = draft.appearance.accent;

  return (
    <>
      <div className="settings-subsection">
        <div className="settings-subsection-heading">
          <div>
            <strong>Theme family</strong>
            <p>Applies to both light and dark; the accent stays independent.</p>
          </div>
        </div>
        <div className="theme-family-grid">
          {THEME_FAMILIES.map((item) => (
            <button
              type="button"
              key={item.id}
              className={`theme-family-card ${family === item.id ? "active" : ""}`}
              aria-pressed={family === item.id}
              onClick={() => {
                setFamily(item.id);
                setDraft({ ...draft, appearance: { ...draft.appearance, theme_family: item.id } });
              }}
            >
              <span className="theme-family-swatches" data-theme-family={item.id} aria-hidden>
                <i style={{ background: "var(--surface-raised)" }} />
                <i style={{ background: "var(--surface-subtle)" }} />
                <i className="theme-family-accent" />
                <i style={{ background: "var(--text-soft)" }} />
              </span>
              <strong>{item.label}</strong>
              <small>{item.blurb}</small>
            </button>
          ))}
        </div>
      </div>

      <div className="settings-subsection">
        <div className="settings-subsection-heading">
          <div>
            <strong>Accent</strong>
            <p>The interactive hue: buttons, links, focus rings, and selection.</p>
          </div>
        </div>
        <div className="accent-grid">
          {THEME_ACCENTS.map((item) => (
            <button
              type="button"
              key={item.id}
              className={`accent-card ${accent === item.id ? "active" : ""}`}
              aria-pressed={accent === item.id}
              onClick={() => {
                setAccent(item.id);
                setDraft({ ...draft, appearance: { ...draft.appearance, accent: item.id } });
              }}
            >
              <span
                className="accent-swatch"
                data-theme-family={family}
                data-accent={item.id === "default" ? undefined : item.id}
                aria-hidden
              />
              {item.label}
              {accent === item.id && <Check className="accent-check" size={14} aria-hidden />}
            </button>
          ))}
        </div>
      </div>
    </>
  );
}

/**
 * The text size in percent. The setting holds a factor, from 0.75 to 2, and one
 * typed before this was a list may fall between the steps: it stays, and is
 * offered with them.
 */
function TextSizeRow({ scale, onChange }: { scale: number; onChange: (scale: number) => void }) {
  const current = Math.round(scale * 100);
  const sizes = [...new Set([...TEXT_SIZES, current])].sort((a, b) => a - b);
  return (
    <SelectRow
      label="Text size"
      value={String(current)}
      options={sizes.map(String)}
      labels={Object.fromEntries(sizes.map((size) => [size, `${size}%`]))}
      onChange={(size) => onChange(Number(size) / 100)}
    />
  );
}

/**
 * Theme and text size, plus keyboard shortcuts. "Keyboard shortcuts" opened the
 * whole appearance page with the shortcuts at the bottom; `view` picks the part
 * each nav entry is about, and omitted renders both.
 */
export function AppearanceSection({
  draft,
  setDraft,
  view,
}: DraftProps & { view?: "appearance" | "shortcuts" }) {
  const showAppearance = view !== "shortcuts";
  const showShortcuts = view !== "appearance";
  function setShortcut(action: ShortcutAction, value: string) {
    setDraft({
      ...draft,
      keyboard_shortcuts: {
        ...draft.keyboard_shortcuts,
        [action]: value,
      },
    });
  }

  const patch = (next: Partial<typeof draft.appearance>) =>
    setDraft({ ...draft, appearance: { ...draft.appearance, ...next } });

  return (
    <div className="settings-stack">
      {showAppearance && (
        <>
          <SelectRow
            label="Theme"
            value={draft.appearance.theme}
            options={["system", "light", "dark"]}
            labels={{ system: "Same as the computer", light: "Light", dark: "Dark" }}
            onChange={(theme) => patch({ theme: theme as AppSettings["appearance"]["theme"] })}
          />
          <ThemePalettePicker draft={draft} setDraft={setDraft} />
          <TextSizeRow
            scale={draft.appearance.font_scale}
            onChange={(font_scale) => patch({ font_scale })}
          />
          <ToggleRow
            label="Reduce motion"
            checked={draft.appearance.reduced_motion}
            onChange={(reduced_motion) => patch({ reduced_motion })}
          />
        </>
      )}
      {showShortcuts && (
        <div className="settings-subsection">
          <div className="settings-subsection-heading">
            <div>
              <strong>Keyboard shortcuts</strong>
              <p>Use Mod for Ctrl on Windows/Linux and Command on macOS.</p>
            </div>
            <button
              type="button"
              className="quiet-action"
              disabled={!Object.keys(draft.keyboard_shortcuts).length}
              onClick={() => setDraft({ ...draft, keyboard_shortcuts: {} })}
            >
              Reset defaults
            </button>
          </div>
          {SHORTCUT_DEFINITIONS.map((item) => (
            <TextRow
              key={item.action}
              label={item.label}
              value={configuredShortcut(draft.keyboard_shortcuts, item.action)}
              onChange={(value) => setShortcut(item.action, value)}
              // Held until it is a combination nothing else uses: every key
              // press on the way to one is not.
              check={(value) =>
                shortcutError({ ...draft.keyboard_shortcuts, [item.action]: value })
              }
              mono
            />
          ))}
          <p className="field-help">Message send remains Enter; use Shift+Enter for a new line.</p>
        </div>
      )}
      {showShortcuts && (
        <StopKeyRow
          value={draft.desktop.stop_key}
          onChange={(stop_key) => setDraft({ ...draft, desktop: { ...draft.desktop, stop_key } })}
        />
      )}
    </div>
  );
}
