import { useEffect, useRef, useState } from "react";
import { Check, FolderClosed, FolderMinus, Pencil, Plus, Trash2, Upload, X } from "lucide-react";
import { useNavigate } from "../app/navigation";
import { toBase64 } from "../api/base64";
import { backend } from "../api/client";
import type { SessionSummary } from "../api/types";
import { appModeOf, draftRoute, ITEM_NOUN, sessionRoute, type AppMode } from "../lib/modeMemory";
import { formatRelative, plural } from "../lib/time";
import { PROJECT_MODE_LABEL, useProjects } from "../store/projects";
import { useSession } from "../store/session";
import { toast } from "../store/toasts";
import type { AttachmentInfo } from "../ws/events";
import { useConfirm } from "./ConfirmDialog";
import { AttachmentChip } from "./MessageControls";
import { modeBadgeClass, projectBadgeClass } from "./ProjectList";
import { afterRowGoes, useFocusOnceDrawn } from "./rowFocus";
import { Tip } from "./Tip";
import { EmptyState, Skeleton } from "./ui/StateViews";

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

/**
 * One project, in the main area (the owner's review, 2026-10-30): its
 * conversations of every mode, the instructions and files every one of them
 * starts with, and a new task or session in the mode on screen.
 */
export function ProjectView({
  projectId,
  mode,
  onClose,
}: {
  projectId: string;
  mode: AppMode;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const confirm = useConfirm();
  const projects = useProjects((state) => state.projects);
  const revision = useProjects((state) => state.revision);
  const load = useProjects((state) => state.load);
  const changed = useProjects((state) => state.changed);
  const project = projects?.find((item) => item.id === projectId);
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null);
  const [files, setFiles] = useState<AttachmentInfo[]>([]);
  const [instructions, setInstructions] = useState(project?.instructions ?? "");
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(project?.name ?? "");
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const renameButton = useRef<HTMLButtonElement>(null);
  const filesRef = useRef<HTMLElement>(null);
  const focusOnceDrawn = useFocusOnceDrawn();
  /** The project whose tasks are listed: only another one's starts empty. */
  const listed = useRef<string | null>(null);

  useEffect(() => {
    if (projects === null) void load();
  }, [projects, load]);

  useEffect(() => {
    setInstructions(project?.instructions ?? "");
    setName(project?.name ?? "");
  }, [project?.instructions, project?.name]);

  // Leaving by the keyboard (Ctrl+1, Ctrl+N) takes the page away without the
  // field ever losing focus, so what was typed there is saved on the way out.
  const unsaved = useRef<{ id: string; instructions: string } | null>(null);
  unsaved.current =
    project && instructions !== project.instructions ? { id: project.id, instructions } : null;
  useEffect(
    () => () => {
      const last = unsaved.current;
      if (!last) return;
      void backend
        .updateProject(last.id, { instructions: last.instructions })
        .then(() => useProjects.getState().load())
        .catch((cause: unknown) =>
          toast({
            level: "error",
            title: "Could not save the project's instructions",
            message: errorText(cause),
          }),
        );
    },
    [],
  );

  useEffect(() => {
    let current = true;
    if (listed.current !== projectId) setSessions(null);
    listed.current = projectId;
    void Promise.all([backend.projectSessions(projectId), backend.projectAttachments(projectId)])
      .then(([rows, attachments]) => {
        if (!current) return;
        setSessions(rows);
        setFiles(attachments);
      })
      .catch((cause: unknown) => {
        if (!current) return;
        setSessions([]);
        toast({ level: "error", title: "Could not load the project", message: errorText(cause) });
      });
    return () => {
      current = false;
    };
  }, [projectId, revision]);

  if (projects !== null && !project) {
    return (
      <section className="project-view">
        <EmptyState
          title="This project no longer exists"
          detail="It may have been deleted. Its tasks and sessions were kept, outside any project."
        />
        <button type="button" className="secondary-action" onClick={onClose}>
          Back to the {ITEM_NOUN[mode].one}
        </button>
      </section>
    );
  }
  if (!project) {
    return (
      <section className="project-view">
        <Skeleton rows={4} label="Loading the project" />
      </section>
    );
  }

  /** Close the field, and go back to the button that opened it. */
  function endRename() {
    setRenaming(false);
    focusOnceDrawn(() => renameButton.current);
  }

  async function rename() {
    const trimmed = name.trim();
    endRename();
    if (!project || !trimmed || trimmed === project.name) {
      setName(project?.name ?? "");
      return;
    }
    try {
      await backend.updateProject(project.id, { name: trimmed });
      await changed();
    } catch (cause) {
      setName(project.name);
      toast({ level: "error", title: "Could not rename the project", message: errorText(cause) });
    }
  }

  async function saveInstructions() {
    if (!project || instructions === project.instructions) return;
    try {
      await backend.updateProject(project.id, { instructions });
      await load();
      toast({ level: "info", title: "Project instructions saved" });
    } catch (cause) {
      toast({ level: "error", title: "Could not save instructions", message: errorText(cause) });
    }
  }

  async function upload(chosen: File[]) {
    if (!project || !chosen.length) return;
    setUploading(true);
    // One the server refuses does not take the ones after it along.
    const refused: string[] = [];
    for (const file of chosen) {
      try {
        const info = await backend.uploadAttachment({
          filename: file.name,
          media_type: file.type || "application/octet-stream",
          content_base64: toBase64(new Uint8Array(await file.arrayBuffer())),
          project_id: project.id,
        });
        setFiles((current) => [...current, info]);
      } catch (cause) {
        refused.push(`${file.name}: ${errorText(cause)}`);
      }
    }
    setUploading(false);
    if (refused.length) {
      toast({
        level: "error",
        title:
          refused.length === 1 ? "Could not add a file" : `Could not add ${refused.length} files`,
        message: refused.join(" "),
      });
    }
  }

  async function removeFile(file: AttachmentInfo) {
    // Nothing brings the file back, so it is asked about first, as in the
    // document library.
    const accepted = await confirm({
      title: `Remove “${file.filename}” from the project?`,
      body: "Flow deletes its copy, and this cannot be undone. Your own file is not touched.",
      confirmLabel: "Remove file",
      tone: "danger",
    });
    if (!accepted) return;
    try {
      await backend.deleteAttachment(file.id);
      setFiles((current) => current.filter((item) => item.id !== file.id));
      // The section, where Tab goes on to the files that are left: not one of
      // their remove buttons, nor "Add files".
      focusOnceDrawn(() => filesRef.current);
    } catch (cause) {
      toast({ level: "error", title: "Could not remove the file", message: errorText(cause) });
    }
  }

  async function removeFromProject(session: SessionSummary, button: HTMLElement) {
    const moveOn = afterRowGoes(button);
    try {
      await backend.updateSession(session.id, { project_id: null });
      useSession.getState().noteProjectOf(session.id, null);
      await changed();
      moveOn();
      toast({ level: "info", title: `Moved “${session.title}” out of the project` });
    } catch (cause) {
      toast({
        level: "error",
        title: `Could not move “${session.title}”`,
        message: errorText(cause),
      });
    }
  }

  async function remove() {
    if (!project) return;
    const accepted = await confirm({
      title: `Delete the project “${project.name}”?`,
      body: "Its instructions and shared files are deleted. Its tasks and sessions are kept, outside any project.",
      confirmLabel: "Delete project",
      tone: "danger",
    });
    if (!accepted) return;
    try {
      await backend.deleteProject(project.id);
      await changed();
      onClose();
      toast({ level: "info", title: `Deleted the project “${project.name}”` });
    } catch (cause) {
      toast({ level: "error", title: "Could not delete the project", message: errorText(cause) });
    }
  }

  return (
    <section className="project-view" aria-labelledby="project-view-title">
      <header className="project-view-head">
        <span className="project-view-icon" aria-hidden>
          <FolderClosed size={20} />
        </span>
        <div className="project-view-title">
          {renaming ? (
            <form
              className="project-rename"
              onSubmit={(event) => {
                event.preventDefault();
                void rename();
              }}
            >
              <input
                // The field appears because the user asked to rename.
                // eslint-disable-next-line jsx-a11y/no-autofocus
                autoFocus
                value={name}
                maxLength={120}
                aria-label="Project name"
                onChange={(event) => setName(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    event.preventDefault();
                    setName(project.name);
                    endRename();
                  }
                }}
              />
              <button type="submit" className="icon-button" aria-label="Save name">
                <Check aria-hidden size={14} />
              </button>
            </form>
          ) : (
            <h1 id="project-view-title">{project.name}</h1>
          )}
          <p>
            Made in{" "}
            <span className={`mode-badge ${projectBadgeClass(project.origin_mode)}`}>
              {PROJECT_MODE_LABEL[appModeOf(project.origin_mode)].toLowerCase()}
            </span>{" "}
            · {plural(project.session_count, "task or session", "tasks and sessions")} · updated{" "}
            {formatRelative(project.updated_at)}
          </p>
        </div>
        <div className="project-view-actions">
          {!renaming && (
            <Tip label="Rename the project">
              <button
                ref={renameButton}
                type="button"
                className="icon-button"
                aria-label="Rename the project"
                onClick={() => setRenaming(true)}
              >
                <Pencil aria-hidden size={15} />
              </button>
            </Tip>
          )}
          <Tip label={`Back to the ${ITEM_NOUN[mode].one}`}>
            <button
              type="button"
              className="icon-button"
              aria-label="Close the project"
              onClick={onClose}
            >
              <X aria-hidden size={16} />
            </button>
          </Tip>
        </div>
      </header>

      <button
        type="button"
        className="primary-action project-view-new"
        onClick={() => {
          // Leave the conversation open behind the project first, as every
          // other "new conversation" control does (B-197).
          useSession.getState().startConversation(mode);
          navigate(draftRoute(mode, project.id));
        }}
      >
        <Plus aria-hidden size={14} />
        {mode === "work" ? "New task in this project" : "New session in this project"}
      </button>

      <section
        className="project-view-section"
        aria-labelledby="project-conversations"
        tabIndex={-1}
        data-row-list
      >
        <h2 id="project-conversations">Tasks and sessions</h2>
        {sessions === null && <Skeleton rows={3} label="Loading tasks and sessions" />}
        {sessions !== null && !sessions.length && (
          <p className="project-view-empty">
            None yet. Tasks and sessions started here, or moved here from the sidebar, stay in this
            project.
          </p>
        )}
        {sessions !== null && sessions.length > 0 && (
          <ul className="project-view-sessions">
            {sessions.map((session) => (
              <li key={session.id} data-row tabIndex={-1} aria-label={session.title}>
                <button
                  type="button"
                  className="project-view-session"
                  onClick={() => navigate(sessionRoute(session.mode, session.id))}
                >
                  <span className="project-view-session-title">{session.title}</span>
                  <span className={`mode-badge ${modeBadgeClass(session.mode)}`}>
                    {modeBadgeClass(session.mode)}
                  </span>
                  <small>{formatRelative(session.updated_at)}</small>
                </button>
                <Tip label="Move out of this project">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Move ${session.title} out of this project`}
                    data-row-action="move-out"
                    onClick={(event) => void removeFromProject(session, event.currentTarget)}
                  >
                    <FolderMinus aria-hidden size={14} />
                  </button>
                </Tip>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="project-view-section" aria-labelledby="project-instructions">
        <h2 id="project-instructions">Instructions</h2>
        <p className="project-view-hint">
          Every task and session in this project starts with these.
        </p>
        <textarea
          rows={5}
          maxLength={16000}
          value={instructions}
          aria-labelledby="project-instructions"
          placeholder="For example: answer as a physics tutor, and cite primary sources."
          onChange={(event) => setInstructions(event.target.value)}
          onBlur={() => void saveInstructions()}
        />
      </section>

      <section
        ref={filesRef}
        className="project-view-section"
        aria-labelledby="project-files"
        tabIndex={-1}
      >
        <h2 id="project-files">Shared files</h2>
        <p className="project-view-hint">
          Text and PDFs are read by the model in every task and session.
        </p>
        {files.length > 0 && (
          <div className="attachment-list" data-no-repeat>
            {files.map((file) => (
              <AttachmentChip
                key={file.id}
                attachment={file}
                onRemove={() => void removeFile(file)}
              />
            ))}
          </div>
        )}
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
          type="button"
          className="secondary-action"
          disabled={uploading}
          onClick={() => fileRef.current?.click()}
        >
          <Upload aria-hidden size={13} />
          {uploading ? "Adding…" : "Add files"}
        </button>
      </section>

      <footer className="project-view-foot">
        <button type="button" className="quiet-action" onClick={() => void remove()}>
          <Trash2 aria-hidden size={13} />
          Delete project
        </button>
      </footer>
    </section>
  );
}
