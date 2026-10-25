import { useEffect, useRef, useState } from "react";
import { FolderKanban, Plus, Trash2, Upload } from "lucide-react";
import { useNavigate } from "../app/navigation";
import { toBase64 } from "../api/base64";
import { backend } from "../api/client";
import type { ProjectSummary, SessionSummary } from "../api/types";
import { formatRelative, plural } from "../lib/time";
import { toast } from "../store/toasts";
import type { AttachmentInfo } from "../ws/events";
import { AttachmentChip } from "./MessageControls";
import { ErrorState, Skeleton } from "./ui/StateViews";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * Projects group chat conversations that share instructions and files (4.12).
 * Every conversation in a project starts with the project's instructions and
 * the text of its shared files.
 */
export function ProjectsSection() {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);

  async function load() {
    try {
      setProjects(await backend.projects());
      setError("");
    } catch (cause) {
      setError(errorText(cause));
      setProjects((current) => current ?? []);
    }
  }

  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    void loadRef.current();
  }, []);

  async function create() {
    const trimmed = name.trim();
    if (!trimmed) return;
    try {
      const project = await backend.createProject({ name: trimmed });
      setName("");
      setOpenId(project.id);
      await load();
    } catch (cause) {
      setError(errorText(cause));
    }
  }

  return (
    <section className="projects-section" aria-labelledby="projects-heading">
      <header>
        <div className="projects-heading">
          <h2 id="projects-heading">Projects</h2>
          <p>Related conversations with shared instructions and files.</p>
        </div>
        <form
          className="project-create"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <input
            value={name}
            maxLength={120}
            onChange={(event) => setName(event.target.value)}
            placeholder="New project name"
            aria-label="New project name"
          />
          <button className="secondary-action" type="submit" disabled={!name.trim()}>
            <Plus aria-hidden size={13} />
            Create
          </button>
        </form>
      </header>
      {projects === null && <Skeleton rows={2} label="Loading projects" />}
      {error && <ErrorState title="Projects" detail={error} onRetry={() => void load()} />}
      {/* One quiet line: the header already says what a project is, and the
          old 9rem empty panel pushed the conversations below the fold. */}
      {projects !== null && !projects.length && !error && (
        <p className="projects-empty">No projects yet. Name one above to start.</p>
      )}
      <div className="project-list">
        {projects?.map((project) => (
          <ProjectCard
            key={project.id}
            project={project}
            open={openId === project.id}
            onToggle={() => setOpenId((current) => (current === project.id ? null : project.id))}
            onChanged={load}
          />
        ))}
      </div>
    </section>
  );
}

function ProjectCard({
  project,
  open,
  onToggle,
  onChanged,
}: {
  project: ProjectSummary;
  open: boolean;
  onToggle: () => void;
  onChanged: () => Promise<void>;
}) {
  const navigate = useNavigate();
  const [instructions, setInstructions] = useState(project.instructions);
  const [files, setFiles] = useState<AttachmentInfo[]>([]);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => setInstructions(project.instructions), [project.instructions]);

  useEffect(() => {
    if (!open) return;
    let current = true;
    void Promise.all([
      backend.projectAttachments(project.id),
      backend.projectSessions(project.id),
    ]).then(
      ([attachments, rows]) => {
        if (!current) return;
        setFiles(attachments);
        setSessions(rows);
      },
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [open, project.id]);

  async function saveInstructions() {
    if (instructions === project.instructions) return;
    try {
      await backend.updateProject(project.id, { instructions });
      await onChanged();
      toast({ level: "info", title: "Project instructions saved" });
    } catch (cause) {
      toast({ level: "error", title: "Could not save instructions", message: errorText(cause) });
    }
  }

  async function upload(chosen: File[]) {
    setBusy(true);
    try {
      for (const file of chosen) {
        const info = await backend.uploadAttachment({
          filename: file.name,
          media_type: file.type || "application/octet-stream",
          content_base64: toBase64(new Uint8Array(await file.arrayBuffer())),
          project_id: project.id,
        });
        setFiles((current) => [...current, info]);
      }
    } catch (cause) {
      toast({ level: "error", title: "Could not add the file", message: errorText(cause) });
    } finally {
      setBusy(false);
    }
  }

  async function removeFile(file: AttachmentInfo) {
    try {
      await backend.deleteAttachment(file.id);
      setFiles((current) => current.filter((item) => item.id !== file.id));
    } catch (cause) {
      toast({ level: "error", title: "Could not remove the file", message: errorText(cause) });
    }
  }

  async function startConversation() {
    try {
      const session = await backend.createSession({ mode: "chat", project_id: project.id });
      navigate(`/chat/${session.id}`);
    } catch (cause) {
      toast({ level: "error", title: "Could not start a conversation", message: errorText(cause) });
    }
  }

  async function remove() {
    try {
      await backend.deleteProject(project.id);
      await onChanged();
      toast({
        level: "info",
        title: `Deleted project “${project.name}”`,
        message: "Its conversations are kept, outside any project.",
      });
    } catch (cause) {
      toast({ level: "error", title: "Could not delete the project", message: errorText(cause) });
    }
  }

  return (
    <article className={`project-card${open ? " open" : ""}`}>
      <button className="project-summary" onClick={onToggle} aria-expanded={open}>
        <FolderKanban aria-hidden size={16} />
        <span>
          <strong>{project.name}</strong>
          <small>
            {plural(project.session_count, "conversation")} · updated{" "}
            {formatRelative(project.updated_at)}
          </small>
        </span>
      </button>
      {open && (
        <div className="project-detail">
          <label className="setting-row setting-row-stacked">
            <span>Instructions for every conversation in this project</span>
            <textarea
              rows={4}
              maxLength={16000}
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
              onBlur={() => void saveInstructions()}
            />
          </label>
          <div className="project-files">
            <strong>Shared files</strong>
            <div className="attachment-list">
              {files.map((file) => (
                <AttachmentChip
                  key={file.id}
                  attachment={file}
                  onRemove={() => void removeFile(file)}
                />
              ))}
              {!files.length && <small>No files yet. Text and PDFs are read by the model.</small>}
            </div>
            <input
              ref={fileRef}
              type="file"
              multiple
              className="sr-only"
              tabIndex={-1}
              aria-label="Add files to this project"
              onChange={(event) => {
                void upload(Array.from(event.target.files ?? []));
                event.target.value = "";
              }}
            />
            <button
              className="secondary-action"
              disabled={busy}
              onClick={() => fileRef.current?.click()}
            >
              <Upload aria-hidden size={13} />
              {busy ? "Adding…" : "Add files"}
            </button>
          </div>
          <div className="project-sessions">
            <strong>Conversations</strong>
            {sessions.map((session) => (
              <button key={session.id} onClick={() => navigate(`/chat/${session.id}`)}>
                {session.title}
                <small>{formatRelative(session.updated_at)}</small>
              </button>
            ))}
            {!sessions.length && <small>None yet.</small>}
          </div>
          <div className="project-actions">
            <button className="primary-action" onClick={() => void startConversation()}>
              <Plus aria-hidden size={13} />
              New conversation in this project
            </button>
            <button className="quiet-action" onClick={() => void remove()}>
              <Trash2 aria-hidden size={13} />
              Delete project
            </button>
          </div>
        </div>
      )}
    </article>
  );
}
