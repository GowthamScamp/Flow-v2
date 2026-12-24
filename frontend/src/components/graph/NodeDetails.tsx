import { lazy, Suspense, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Crosshair,
  ExternalLink,
  GitCompareArrows,
  MessageSquareText,
  Target,
  X,
  Zap,
} from "lucide-react";
import type {
  CodeGraphDetails,
  CodeGraphOutlineItem,
  CodeGraphViewNode,
  GraphNodeRef,
} from "../../api/types";
import { CallHierarchy } from "./CallHierarchy";
import { Skeleton } from "../ui/StateViews";

// The highlighter comes with the first code preview, not with the map.
const CodePreview = lazy(() =>
  import("./CodePreview").then((module) => ({ default: module.CodePreview })),
);

/**
 * Everything the graph knows about one node, as the accessible interface to
 * the map: what it is, its code, what it imports and who imports it (by name),
 * its call hierarchy and its outline -- each connection one click from "how
 * exactly are these linked?".
 */

const CALLABLE = new Set(["function", "method"]);
const HAS_OUTLINE = new Set(["file", "class", "interface", "type"]);

export function nodeName(node: { qualname?: string | null; label?: string | null; id: string }) {
  return node.qualname ?? node.label ?? node.id;
}

/** A file can import dozens of names from another: the first few, then a choice. */
const NAMES_SHOWN = 6;

function RefNames({ names }: { names: string[] }) {
  const [all, setAll] = useState(false);
  if (!names.length) return null;
  const hidden = all ? 0 : names.length - NAMES_SHOWN;
  return (
    <span className="cg-ref-names">
      {(hidden > 0 ? names.slice(0, NAMES_SHOWN) : names).join(", ")}
      {hidden > 0 && (
        <>
          {" "}
          <button type="button" className="cg-link" onClick={() => setAll(true)}>
            and {hidden} more
          </button>
        </>
      )}
    </span>
  );
}

function CopyPath({ path }: { path: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="cg-copy"
      aria-label={copied ? "Path copied" : "Copy path"}
      title={copied ? "Copied" : "Copy path"}
      onClick={() => {
        navigator.clipboard
          ?.writeText(path)
          .then(() => {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1_500);
          })
          // The desktop shell can refuse the clipboard; the path is on screen.
          .catch(() => undefined);
      }}
    >
      {copied ? <Check size={11} aria-hidden /> : <Copy size={11} aria-hidden />}
    </button>
  );
}

function RefList({
  title,
  items,
  onJump,
  onConnection,
  direction,
}: {
  title: string;
  items: GraphNodeRef[];
  onJump: (item: GraphNodeRef) => void;
  /** Show how the selected node and this item connect. */
  onConnection?: (item: GraphNodeRef, direction: "out" | "in") => void;
  /** Whether the selected node points at these items ("out") or they at it. */
  direction: "out" | "in";
}) {
  if (!items.length) return null;
  return (
    <section className="cg-refs">
      <h5>
        {title} <span>({items.length})</span>
      </h5>
      <ul>
        {items.slice(0, 25).map((item) => (
          <li key={`${title}:${item.id}`} className="cg-ref">
            <button type="button" onClick={() => onJump(item)} title={item.path ?? item.id}>
              {nodeName(item)}
            </button>
            <RefNames names={item.names ?? []} />
            {onConnection && (
              <button
                type="button"
                className="cg-ref-why"
                aria-label={`How it connects to ${nodeName(item)}`}
                title="How they connect"
                onClick={() => onConnection(item, direction)}
              >
                <GitCompareArrows size={11} aria-hidden />
              </button>
            )}
          </li>
        ))}
      </ul>
      {items.length > 25 && <p className="cg-note">…and {items.length - 25} more.</p>}
    </section>
  );
}

function Outline({
  items,
  path,
  onJump,
}: {
  items: CodeGraphOutlineItem[];
  path: string | null;
  onJump: (item: GraphNodeRef) => void;
}) {
  if (!items.length) return null;
  return (
    <ul className="cg-outline">
      {items.map((item) => (
        <li key={item.id}>
          <button
            type="button"
            className="cg-link"
            onClick={() =>
              onJump({
                id: item.id,
                kind: item.kind,
                label: item.label,
                qualname: null,
                path,
                line: item.line,
              })
            }
            title={item.signature ?? undefined}
          >
            <span className="cg-outline-kind">{item.kind}</span> {item.label}
          </button>
          {item.line && <span className="cg-node-meta">:{item.line}</span>}
          <Outline items={item.children} path={path} onJump={onJump} />
        </li>
      ))}
    </ul>
  );
}

function Section({
  title,
  defaultOpen,
  children,
}: {
  title: string;
  defaultOpen: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="cg-section">
      <button
        type="button"
        className="cg-section-toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
        {title}
      </button>
      {open && <div className="cg-section-body">{children}</div>}
    </section>
  );
}

export function NodeDetails({
  workspaceId,
  node,
  details,
  refreshKey,
  error,
  onClose,
  onBack,
  onForward,
  onOpen,
  onExplore,
  onFocus,
  onImpact,
  onJump,
  onConnection,
  onAsk,
}: {
  workspaceId: string;
  node: CodeGraphViewNode | undefined;
  details: CodeGraphDetails | null;
  /** Changes when the code did. */
  refreshKey?: number;
  error: string | null;
  onClose: () => void;
  onBack?: () => void;
  onForward?: () => void;
  onOpen?: (path: string, line: number | null) => void;
  onExplore: () => void;
  onFocus: () => void;
  onImpact: () => void;
  onJump: (item: GraphNodeRef) => void;
  onConnection: (item: GraphNodeRef, direction: "out" | "in") => void;
  onAsk?: () => void;
}) {
  const kind = details?.kind ?? node?.kind;
  const path = details?.path ?? node?.path ?? null;
  const line = details?.line ?? node?.line ?? null;
  const name = details ? nodeName(details) : (node?.label ?? node?.id ?? "");
  const signature =
    typeof details?.attributes.signature === "string" ? details.attributes.signature : "";
  const doc = typeof details?.attributes.doc === "string" ? details.attributes.doc : "";
  const endLine =
    typeof details?.attributes.end_line === "number" ? details.attributes.end_line : null;
  const metrics = details?.metrics;
  const isCode = kind === "file" || (kind !== "package" && kind !== "directory" && line !== null);
  const id = details?.id ?? node?.id ?? "";
  return (
    <div className="cg-details" role="region" aria-label={`Details for ${name}`}>
      <div className="cg-details-head">
        {(onBack || onForward) && (
          <span className="cg-history">
            <button
              type="button"
              onClick={onBack}
              disabled={!onBack}
              aria-label="Back"
              title="Back (Alt+Left)"
            >
              <ArrowLeft size={12} aria-hidden />
            </button>
            <button
              type="button"
              onClick={onForward}
              disabled={!onForward}
              aria-label="Forward"
              title="Forward (Alt+Right)"
            >
              <ArrowRight size={12} aria-hidden />
            </button>
          </span>
        )}
        <strong>{name}</strong>
        <button type="button" onClick={onClose} aria-label="Close details">
          <X size={12} aria-hidden />
        </button>
      </div>
      <p className="cg-details-meta">
        {kind}
        {path ? ` · ${path}${line ? `:${line}` : ""}` : ""}
        {path && <CopyPath path={path} />}
      </p>
      {metrics && (
        <p className="cg-metrics">
          <span>{metrics.loc.toLocaleString()} lines</span>
          <span title="Code relationships into it">used by {metrics.fan_in}</span>
          <span title="Code relationships out of it">uses {metrics.fan_out}</span>
        </p>
      )}
      {signature && <pre className="cg-signature">{signature}</pre>}
      {doc && <p className="cg-doc">{doc}</p>}
      <div className="cg-details-actions">
        {onOpen && path && kind !== "package" && (
          <button type="button" onClick={() => onOpen(path, line)}>
            <ExternalLink size={12} aria-hidden /> Open
          </button>
        )}
        {(kind === "file" || kind === "community" || kind === "directory") && (
          <button type="button" onClick={onExplore}>
            <Crosshair size={12} aria-hidden /> Explore
          </button>
        )}
        {kind !== "community" && kind !== "directory" && (
          <>
            <button type="button" onClick={onFocus}>
              <Target size={12} aria-hidden /> Neighbours
            </button>
            <button type="button" onClick={onImpact}>
              <Zap size={12} aria-hidden /> Impact
            </button>
          </>
        )}
        {onAsk && (
          <button type="button" onClick={onAsk}>
            <MessageSquareText size={12} aria-hidden /> Ask in chat
          </button>
        )}
      </div>
      {error && <p className="graph-panel-error">{error}</p>}
      {details && path && isCode && (
        <Section key={`code:${id}`} title="Code" defaultOpen={kind !== "file"}>
          <Suspense fallback={<Skeleton rows={5} label="Loading the code" />}>
            <CodePreview
              workspaceId={workspaceId}
              path={path}
              line={kind === "file" ? null : line}
              endLine={kind === "file" ? null : endLine}
              onOpen={onOpen}
            />
          </Suspense>
        </Section>
      )}
      {details && (
        <>
          <RefList
            title="Imports"
            items={details.imports.filter((item) => item.kind !== "package")}
            onJump={onJump}
            onConnection={onConnection}
            direction="out"
          />
          <RefList
            title="External imports"
            items={details.imports.filter((item) => item.kind === "package")}
            onJump={onJump}
            onConnection={onConnection}
            direction="out"
          />
          <RefList
            title="Imported by"
            items={details.imported_by}
            onJump={onJump}
            onConnection={onConnection}
            direction="in"
          />
          <RefList
            title="Called by"
            items={details.callers}
            onJump={onJump}
            onConnection={onConnection}
            direction="in"
          />
          <RefList
            title="Calls"
            items={details.callees}
            onJump={onJump}
            onConnection={onConnection}
            direction="out"
          />
          <RefList
            title="Extends"
            items={details.extends}
            onJump={onJump}
            onConnection={onConnection}
            direction="out"
          />
          <RefList
            title="Subclasses"
            items={details.subclasses}
            onJump={onJump}
            onConnection={onConnection}
            direction="in"
          />
          <RefList
            title="Tested by"
            items={details.tested_by}
            onJump={onJump}
            onConnection={onConnection}
            direction="in"
          />
        </>
      )}
      {details && kind && CALLABLE.has(kind) && (
        <Section key={`calls:${id}`} title="Call hierarchy" defaultOpen={false}>
          <CallHierarchy
            workspaceId={workspaceId}
            root={details.id}
            refreshKey={refreshKey}
            onJump={onJump}
          />
        </Section>
      )}
      {details && kind && HAS_OUTLINE.has(kind) && details.outline.length > 0 && (
        <Section key={`outline:${id}`} title="Outline" defaultOpen={kind === "file"}>
          <Outline items={details.outline} path={path} onJump={onJump} />
        </Section>
      )}
      {details &&
        kind !== "file" &&
        !HAS_OUTLINE.has(kind ?? "") &&
        details.contains.length > 0 && (
          <RefList title="Contains" items={details.contains} onJump={onJump} direction="out" />
        )}
    </div>
  );
}
