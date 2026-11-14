import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, FolderClosed, Plus, X } from "lucide-react";
import type { ProjectMode } from "../api/types";
import { matchesProject, PROJECT_MODE_LABEL, useProjects } from "../store/projects";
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
 * The class that gives a mode its own colour, wherever it is drawn. Code had
 * none, so its badge in the sidebar was plain grey while the top bar's was
 * coloured (the owner's review, 2026-11-14).
 */
export function modeBadgeClass(mode: string): "chat" | "research" | "code" {
  return mode === "research" ? "research" : mode === "chat" ? "chat" : "code";
}

/**
 * The sidebar's Projects (the owner's review, 2026-10-30): the same projects
 * in Chat, Research and Code, each with the mode it was made in at the end of
 * its row. A new project is made in the mode on screen.
 */
export function ProjectList({
  query,
  mode,
  activeProjectId,
  onOpenProject,
}: {
  query: string;
  mode: ProjectMode;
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

  async function submit() {
    if (!name.trim() || creating) return;
    setCreating(true);
    const project = await create(name, mode);
    setCreating(false);
    if (!project) return;
    setName("");
    setNaming(false);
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
          {projects !== null && projects.length > 0 && <small>{projects.length}</small>}
          {open ? <ChevronDown aria-hidden size={13} /> : <ChevronRight aria-hidden size={13} />}
        </button>
        <Tip label="New project">
          <button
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
                    setNaming(false);
                    setName("");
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
                onClick={() => {
                  setNaming(false);
                  setName("");
                }}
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
              {shown.map((project) => (
                <li key={project.id}>
                  <button
                    type="button"
                    className={`project-row${project.id === activeProjectId ? " active" : ""}`}
                    aria-current={project.id === activeProjectId ? "page" : undefined}
                    title={`${project.name} · made in ${PROJECT_MODE_LABEL[project.origin_mode]}`}
                    onClick={() => onOpenProject(project.id)}
                  >
                    <FolderClosed aria-hidden size={14} />
                    <span className="project-row-name">{project.name}</span>
                    {project.session_count > 0 && (
                      <small className="project-row-count">{project.session_count}</small>
                    )}
                    <span className={`mode-badge ${modeBadgeClass(project.origin_mode)}`}>
                      {PROJECT_MODE_LABEL[project.origin_mode].toLowerCase()}
                    </span>
                  </button>
                </li>
              ))}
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
