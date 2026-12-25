import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, FolderClosed, FolderCode, Plus, X } from "lucide-react";
import { appModeOf, type AppMode } from "../lib/modeMemory";
import { plural } from "../lib/time";
import { matchesProject, PROJECT_MODE_LABEL, useProjects } from "../store/projects";
import { useFocusOnceDrawn } from "./rowFocus";
import { Tip } from "./Tip";
import { Skeleton } from "./ui/StateViews";

const COLLAPSED_KEY = "flow:sidebar-projects-collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function writeCollapsed(value: boolean): void {
  try {
    window.localStorage.setItem(COLLAPSED_KEY, value ? "1" : "0");
  } catch {
    // A convenience only: the section simply opens expanded next time.
  }
}

/**
 * The class that gives a conversation's kind its own colour, wherever it is
 * drawn: a Work task, a Work task that researches, or Code. Code had none, so
 * its badge in the sidebar was plain grey while the top bar's was coloured
 * (the owner's review, 2026-11-14).
 */
export function modeBadgeClass(mode: string): "work" | "research" | "code" {
  if (mode === "research") return "research";
  return appModeOf(mode) === "work" ? "work" : "code";
}

/** A project belongs to a mode, never to research: 2.x research projects are Work's. */
export function projectBadgeClass(origin: string): "work" | "code" {
  return appModeOf(origin) === "work" ? "work" : "code";
}

/**
 * The sidebar's Projects (the owner's review, 2026-10-30): the same projects
 * in Work and Code. A new project is made in the mode on screen.
 *
 * A row is an icon, a name and a faint count. The icon says which mode the
 * project was made in, by its shape as well as its colour; the tooltip and a
 * screen reader say it in words. It was a boxed word at the end of every row,
 * which drew the eye before the names did (the owner's review, 2026-12-25).
 */
export function ProjectList({
  query,
  mode,
  activeProjectId,
  onOpenProject,
}: {
  query: string;
  mode: AppMode;
  activeProjectId: string | null;
  onOpenProject: (id: string) => void;
}) {
  const projects = useProjects((state) => state.projects);
  const error = useProjects((state) => state.error);
  const load = useProjects((state) => state.load);
  const create = useProjects((state) => state.create);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const newButton = useRef<HTMLButtonElement>(null);
  const focusOnceDrawn = useFocusOnceDrawn();

  useEffect(() => {
    if (projects === null) void load();
  }, [projects, load]);

  const searching = query.trim().length > 0;
  const shown = (projects ?? []).filter((project) => !searching || matchesProject(project, query));
  // A search shows its matches even in a collapsed section.
  const open = !collapsed || searching;

  function toggle() {
    setCollapsed((value) => {
      writeCollapsed(!value);
      return !value;
    });
  }

  /** Close the name field, and go back to the button that opened it. */
  function endNaming() {
    setNaming(false);
    setName("");
    focusOnceDrawn(() => newButton.current);
  }

  async function submit() {
    if (!name.trim() || creating) return;
    setCreating(true);
    const project = await create(name, mode);
    setCreating(false);
    if (!project) return;
    endNaming();
    onOpenProject(project.id);
  }

  return (
    <section className="sidebar-projects" aria-labelledby="sidebar-projects-heading">
      <div className="sidebar-section-head">
        <button
          type="button"
          className="sidebar-section-toggle"
          aria-expanded={open}
          aria-controls="sidebar-project-rows"
          onClick={toggle}
        >
          {/* The label leads, as RECENTS does, so both start on the sidebar's
              column; the chevron follows the count. */}
          <span id="sidebar-projects-heading">Projects</span>
          {/* Open, the rows are their own count. */}
          {!open && projects !== null && projects.length > 0 && <small>{projects.length}</small>}
          {open ? <ChevronDown aria-hidden size={13} /> : <ChevronRight aria-hidden size={13} />}
        </button>
        <Tip label="New project">
          <button
            ref={newButton}
            data-no-repeat
            type="button"
            className="icon-button"
            aria-label="New project"
            onClick={() => {
              setNaming(true);
              if (collapsed) toggle();
            }}
          >
            <Plus aria-hidden size={14} />
          </button>
        </Tip>
      </div>
      {open && (
        <div id="sidebar-project-rows" className="sidebar-project-body">
          {naming && (
            <form
              className="project-new"
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
            >
              <input
                // The form opens because the user asked to name a project.
                // eslint-disable-next-line jsx-a11y/no-autofocus
                autoFocus
                value={name}
                maxLength={120}
                placeholder="Project name"
                aria-label="New project name"
                onChange={(event) => setName(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    event.preventDefault();
                    endNaming();
                  }
                }}
              />
              <button
                type="submit"
                className="secondary-action"
                disabled={!name.trim() || creating}
              >
                {creating ? "Creating…" : "Create"}
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label="Cancel new project"
                onClick={endNaming}
              >
                <X aria-hidden size={13} />
              </button>
            </form>
          )}
          {projects === null && <Skeleton rows={2} label="Loading projects" />}
          {error && (
            <p className="session-status" role="status">
              {error}
            </p>
          )}
          {shown.length > 0 && (
            <ul className="project-rows">
              {shown.map((project) => {
                const kind = projectBadgeClass(project.origin_mode);
                const Icon = kind === "code" ? FolderCode : FolderClosed;
                const about = `made in ${PROJECT_MODE_LABEL[appModeOf(project.origin_mode)]} · ${plural(project.session_count, "task or session", "tasks and sessions")}`;
                return (
                  <li key={project.id}>
                    <button
                      type="button"
                      className={`project-row ${kind}${project.id === activeProjectId ? " active" : ""}`}
                      aria-current={project.id === activeProjectId ? "page" : undefined}
                      title={`${project.name} · ${about}`}
                      onClick={() => onOpenProject(project.id)}
                    >
                      <Icon aria-hidden size={15} />
                      <span className="project-row-name">{project.name}</span>
                      <span className="sr-only"> · {about}</span>
                      {project.session_count > 0 && (
                        <small aria-hidden className="project-row-count">
                          {project.session_count}
                        </small>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {projects !== null && !shown.length && !naming && (
            <p className="sidebar-empty-line">
              {searching
                ? "No project matches this search."
                : "No projects yet. Use + to make one."}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
