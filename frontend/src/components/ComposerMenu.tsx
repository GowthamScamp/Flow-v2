import * as Popover from "@radix-ui/react-popover";
import { FileText, FlaskConical, Globe, Lightbulb, Paperclip, Plus } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { MenuChoice } from "./ui/MenuButton";
import { useResearchChoice } from "./research/ResearchChip";
import { useResearchFormat } from "./research/ResearchOptions";
import { useThinkToggle } from "./ThinkToggle";
import { useWebSearchChoice } from "./WebSearchMenu";

/**
 * The composer's ＋: attach files, and how the next message is worked on --
 * research, its format, web search, thinking. One place for all of it, so the
 * box itself stays quiet: a choice that differs from the default shows as a
 * chip beside ＋ (Composer.tsx), and everything else waits in here.
 *
 * Each setting is a row of choices on the panel itself rather than a menu
 * inside a menu, and each choice says what it does.
 */
export function ComposerMenu({ onAttach }: { onAttach: () => void }) {
  const [open, setOpen] = useState(false);
  const research = useResearchChoice();
  const format = useResearchFormat();
  const web = useWebSearchChoice();
  const think = useThinkToggle();

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button
          type="button"
          className="composer-tool composer-plus"
          aria-label="Add files and options"
          title="Attach files, and choose research, web search and thinking"
        >
          <Plus aria-hidden size={17} />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className="composer-menu"
          side="top"
          align="start"
          sideOffset={10}
          collisionPadding={12}
          aria-label="Add files and options"
        >
          <button
            type="button"
            className="composer-menu-item"
            onClick={() => {
              setOpen(false);
              onAttach();
            }}
          >
            <Paperclip aria-hidden size={15} />
            <span>
              <strong>Attach files</strong>
              <small>Images, PDFs or text files. You can also paste or drop them.</small>
            </span>
          </button>

          {research.visible && (
            <ChoiceRow
              label="Research"
              icon={<FlaskConical aria-hidden size={14} />}
              value={research.value}
              choices={research.choices}
              onChange={(next) => {
                // Turning research on or off can start a new task; the panel
                // would otherwise stay open over the screen it leaves.
                if (next !== research.value) setOpen(false);
                research.choose(next);
              }}
            />
          )}
          {format.visible && (
            <ChoiceRow
              label="Format"
              icon={<FileText aria-hidden size={14} />}
              value={format.value}
              choices={format.choices}
              onChange={format.choose}
            />
          )}
          {web.visible && (
            <ChoiceRow
              label="Web search"
              icon={<Globe aria-hidden size={14} />}
              value={web.value}
              choices={web.choices}
              onChange={(next) => void web.choose(next)}
            />
          )}
          {think.visible && (
            <div className="composer-menu-row composer-menu-switch">
              <span className="composer-menu-label">
                <Lightbulb aria-hidden size={14} />
                Thinking
              </span>
              <button
                type="button"
                role="switch"
                aria-checked={think.on}
                aria-label="Thinking"
                className={think.on ? "on" : ""}
                onClick={() => void think.toggle()}
              >
                <i aria-hidden />
              </button>
              <small>
                {think.on
                  ? "The model reasons before it answers, which takes longer."
                  : "Off, for faster answers. Turn it on for harder questions."}
              </small>
            </div>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** One setting: its name, its choices side by side, and what the current one does. */
function ChoiceRow<T extends string>({
  label,
  icon,
  value,
  choices,
  onChange,
}: {
  label: string;
  icon: ReactNode;
  value: T;
  choices: readonly MenuChoice<T>[];
  onChange: (value: T) => void;
}) {
  const current = choices.find((choice) => choice.value === value);
  return (
    <div className="composer-menu-row" role="group" aria-label={label}>
      <span className="composer-menu-label">
        {icon}
        {label}
      </span>
      <div className="composer-menu-choices">
        {choices.map((choice) => (
          <button
            key={choice.value}
            type="button"
            aria-pressed={choice.value === value}
            title={choice.hint}
            onClick={() => onChange(choice.value)}
          >
            {choice.label}
          </button>
        ))}
      </div>
      {current?.hint && <small>{current.hint}</small>}
    </div>
  );
}
