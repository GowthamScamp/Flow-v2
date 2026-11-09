import { Globe, GlobeLock } from "lucide-react";
import { backend } from "../api/client";
import { webSearchChoices, webSearchMode, type WebSearchMode } from "../lib/webSearch";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";
import { MenuButton } from "./ui/MenuButton";

/**
 * The composer's web search choice, the same in every mode (ADR-057): Off,
 * Ask before each search, or Auto. The icon says which at a glance.
 */
export function WebSearchMenu() {
  const settings = useApp((state) => state.bootstrap?.settings);
  const refresh = useApp((state) => state.refresh);
  const mode = useSession((state) => state.mode);
  const value = webSearchMode(settings?.research.web_search);
  if (!settings) return null;

  async function choose(next: WebSearchMode) {
    if (!settings || next === value) return;
    try {
      await backend.saveSettings({
        ...settings,
        research: { ...settings.research, web_search: next },
      });
      await refresh();
    } catch (cause) {
      toast({
        level: "error",
        title: "Could not change web search",
        message: cause instanceof Error ? cause.message : String(cause),
      });
    }
  }

  const Icon = value === "ask" ? GlobeLock : Globe;
  return (
    <MenuButton
      label="Web search"
      value={value}
      choices={webSearchChoices(mode === "skeleton" ? "chat" : mode)}
      onChange={(next) => void choose(next)}
      icon={<Icon aria-hidden size={14} />}
      className={`web-search-menu ${value}`}
    />
  );
}
