import { useState } from "react";
import { ChevronDown, ChevronRight, FlaskConical, MessageSquareText, X } from "lucide-react";
import { dependentsByFolder, impactPrompt, type FolderGroup, type ImpactView } from "./impact";

/**
 * What a change reaches: the tests to run and what depends on it, by folder.
 * Answers the question before an edit, and the same one about edits already made.
 */

const OPEN_FOLDERS = 2;
/** A long list of tests would push what depends on it out of sight. */
const TESTS_SHOWN = 12;

function PathList({ paths, onJump }: { paths: string[]; onJump: (path: string) => void }) {
  return (
    <ul className="cg-impact-files">
      {paths.map((path) => (
        <li key={path}>
          <button type="button" className="cg-link" title={path} onClick={() => onJump(path)}>
            {path}
          </button>
        </li>
      ))}
    </ul>
  );
}

function Folder({
  group,
  defaultOpen,
  onJump,
}: {
  group: FolderGroup;
  defaultOpen: boolean;
  onJump: (path: string) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="cg-section">
      <button
        type="button"
        className="cg-section-toggle cg-impact-folder"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
        <span>{group.folder}</span>
        <span className="cg-node-meta">{group.files.length}</span>
      </button>
      {open && <PathList paths={group.files} onJump={onJump} />}
    </section>
  );
}

function TestList({ tests, onJump }: { tests: string[]; onJump: (path: string) => void }) {
  const [all, setAll] = useState(false);
  const hidden = all ? 0 : tests.length - TESTS_SHOWN;
  return (
    <>
      <PathList paths={hidden > 0 ? tests.slice(0, TESTS_SHOWN) : tests} onJump={onJump} />
      {hidden > 0 && (
        <button type="button" className="cg-link" onClick={() => setAll(true)}>
          and {hidden} more
        </button>
      )}
    </>
  );
}

export function ImpactPanel({
  view,
  onClose,
  onJump,
  onAsk,
}: {
  view: ImpactView;
  onClose: () => void;
  onJump: (path: string) => void;
  onAsk?: (text: string) => void;
}) {
  const { data } = view;
  const folders = dependentsByFolder(data);
  const dependents = folders.reduce((sum, group) => sum + group.files.length, 0);
  return (
    <div className="cg-details cg-impact" role="region" aria-label={view.title}>
      <div className="cg-details-head">
        <strong>{view.title}</strong>
        <button type="button" onClick={onClose} aria-label="Close the impact list">
          <X size={12} aria-hidden />
        </button>
      </div>
      <p className="cg-doc">
        {data.file_count === 0
          ? "Nothing else in the code graph depends on this."
          : `${data.file_count.toLocaleString()} ${data.file_count === 1 ? "file" : "files"} can be affected.`}{" "}
        Links are found from imports and names, so a dynamic call can be missed.
      </p>
      {onAsk && (
        <div className="cg-details-actions">
          <button type="button" onClick={() => onAsk(impactPrompt(view))}>
            <MessageSquareText size={12} aria-hidden /> Ask in chat
          </button>
        </div>
      )}
      {data.changed.length > 0 && (
        <section className="cg-refs">
          <h5>
            Changed <span>({data.changed.length})</span>
          </h5>
          <PathList paths={data.changed} onJump={onJump} />
        </section>
      )}
      <section className="cg-refs">
        <h5>
          <FlaskConical size={11} aria-hidden /> Tests to run <span>({data.tests.length})</span>
        </h5>
        {data.tests.length === 0 ? (
          <p className="cg-note">No test files depend on this, so nothing would catch a mistake.</p>
        ) : (
          <TestList tests={data.tests} onJump={onJump} />
        )}
      </section>
      {dependents > 0 && (
        <section className="cg-refs">
          <h5>
            Depends on it <span>({dependents})</span>
          </h5>
          {folders.map((group, index) => (
            <Folder
              key={group.folder}
              group={group}
              defaultOpen={index < OPEN_FOLDERS}
              onJump={onJump}
            />
          ))}
        </section>
      )}
    </div>
  );
}
