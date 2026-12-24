import { useCallback, useEffect, useState } from "react";
import { BookOpen, FolderOpen, RefreshCw, TriangleAlert } from "lucide-react";
import { backend } from "../../api/client";
import type { SkillList } from "../../api/types";
import { EmptyState, ErrorState, Skeleton } from "../ui/StateViews";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * The skills in Flow's skills folder, and the ones it could not read with the
 * reason. Read-only: a skill is added or removed as a folder.
 */
export function SkillsList() {
  const openFolder = window.flowDesktop?.openFolder;
  const [list, setList] = useState<SkillList | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setList(await backend.skills());
    } catch (cause) {
      setError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function open() {
    if (!openFolder) return;
    setStatus("");
    const opened = await openFolder("skills").catch(() => false);
    if (!opened) setStatus("The skills folder could not be opened.");
  }

  return (
    <section className="settings-subsection" aria-labelledby="skills-heading">
      <div className="settings-subsection-heading">
        <div>
          <strong id="skills-heading">Skills</strong>
          <p>Instructions for work you do often. New tasks use these when they fit.</p>
        </div>
      </div>
      {error ? (
        <ErrorState title="Could not load the skills" detail={error} onRetry={() => void load()} />
      ) : list === null ? (
        <Skeleton rows={2} label="Loading the skills" />
      ) : (
        <>
          {list.skills.length === 0 && list.problems.length === 0 ? (
            <EmptyState
              title="No skills yet"
              detail="A skill is a folder with a SKILL.md file in it. Put one in the skills folder."
            />
          ) : (
            <ul className="access-list" aria-label="Skills">
              {list.skills.map((skill) => (
                <li key={`skill-${skill.name}`} className="access-item">
                  <BookOpen aria-hidden size={16} />
                  <span className="access-item-text">
                    <strong>{skill.name}</strong>
                    <small>{skill.description}</small>
                  </span>
                </li>
              ))}
              {list.problems.map((problem, index) => (
                <li key={`problem-${index}`} className="access-item">
                  <TriangleAlert aria-hidden size={16} />
                  <span className="access-item-text">
                    <strong>{problem.name} · Not used</strong>
                    <small>{problem.message}</small>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="settings-hint">Skills folder: {list.folder}</p>
        </>
      )}
      <div className="card-actions">
        {openFolder && (
          <button type="button" onClick={() => void open()}>
            <FolderOpen aria-hidden size={12} />
            Open skills folder
          </button>
        )}
        <button type="button" disabled={list === null && !error} onClick={() => void load()}>
          <RefreshCw aria-hidden size={12} />
          Look again
        </button>
      </div>
      {status && (
        <p className="inline-status" role="status">
          {status}
        </p>
      )}
    </section>
  );
}
