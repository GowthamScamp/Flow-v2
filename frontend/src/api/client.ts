import type {
  AppSettings,
  Bootstrap,
  ModelInfo,
  OperationRecord,
  ProviderProfile,
  ProviderProfileCreateInput,
  ProviderProfileUpdateInput,
  ProviderCatalogPreset,
  ProviderTestResult,
  ProviderRuntimeStatus,
  LibraryChunk,
  LibraryDocument,
  MemoryHealth,
  SessionSummary,
  WorkspaceProfile,
  PermissionMap,
  PermissionSettings,
  PermissionMode,
  ToolPermissionMap,
  ArtifactRecord,
  DocumentCreateInput,
  CodeGraphDetails,
  CodeGraphEdgeDetails,
  CodeGraphExport,
  CodeGraphHidden,
  CodeGraphImpact,
  CodeGraphInsights,
  CodeGraphLevel,
  CodeGraphModule,
  CodeGraphOverview,
  CodeGraphStatus,
  CodeGraphView,
  GraphHop,
  GraphNodeRef,
  ResearchDocument,
  ResearchNote,
  ResearchSource,
  RunRecord,
  UsageReport,
  ReportCitation,
  SearchProfile,
  SearchProfileCreateInput,
  SearchProfileTestResult,
  SearchProfileUpdateInput,
  ConversationSettings,
  ProjectSummary,
  SearchResult,
} from "./types";
import type { components } from "./generated";
import type { AttachmentInfo } from "../ws/events";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: components["schemas"]["ErrorCode"] | null,
    readonly hint: string | null,
    readonly requestId: string | null,
  ) {
    super(hint ? `${message} ${hint}` : message);
    this.name = "ApiError";
  }
}

let tokenPromise: Promise<string | null> | null = null;

export function authToken(): Promise<string | null> {
  if (!tokenPromise) {
    tokenPromise = window.flowDesktop?.getAuthToken?.().catch(() => null) ?? Promise.resolve(null);
  }
  return tokenPromise;
}

const DEFAULT_API_TIMEOUT_MS = 30_000;

/**
 * Anything that can start or wait on a managed vLLM server.
 *
 * The supervisor gives vLLM 180s to load weights and advertise the model
 * (_READY_DEADLINE_SECONDS in llm/vllm_runtime.py). The client used to abort a
 * test at 90s and model discovery at 30s -- both of which can trigger that same
 * start -- so a cold managed profile reliably reported a client-side timeout
 * while the server was still doing exactly what it was asked to. This must stay
 * above the server deadline so the server's own, specific error wins the race.
 */
const RUNTIME_START_TIMEOUT_MS = 200_000;

function boundedSignal(source: AbortSignal | null | undefined, timeoutMs: number) {
  const controller = new AbortController();
  const onAbort = () => controller.abort(source?.reason);
  if (source?.aborted) onAbort();
  else source?.addEventListener("abort", onAbort, { once: true });
  const timer = window.setTimeout(
    () => controller.abort(new DOMException("Request timed out", "TimeoutError")),
    timeoutMs,
  );
  return {
    signal: controller.signal,
    cleanup: () => {
      window.clearTimeout(timer);
      source?.removeEventListener("abort", onAbort);
    },
  };
}

export async function api<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs = DEFAULT_API_TIMEOUT_MS,
): Promise<T> {
  const token = await authToken();
  const headers = new Headers(init.headers);
  headers.set("accept", "application/json");
  if (init.body) headers.set("content-type", "application/json");
  if (token) headers.set("authorization", `Bearer ${token}`);
  const bounded = boundedSignal(init.signal, timeoutMs);
  let response: Response;
  let body: unknown;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      headers,
      signal: bounded.signal,
      cache: "no-store",
    });
    try {
      body = await response.json();
    } catch (error) {
      // An invalid/non-JSON response still falls back to the HTTP status below,
      // but an abort must escape so the outer handler can distinguish timeout
      // from caller cancellation. The timeout covers the complete body read,
      // not merely receipt of response headers.
      if (bounded.signal.aborted) throw error;
      body = null;
    }
  } catch (error) {
    if (bounded.signal.aborted && !init.signal?.aborted) {
      throw new Error(`Request timed out after ${Math.ceil(timeoutMs / 1000)} seconds`, {
        cause: error,
      });
    }
    throw error;
  } finally {
    bounded.cleanup();
  }
  if (!response.ok) {
    const record = body && typeof body === "object" ? (body as Record<string, unknown>) : null;
    const detail = record?.detail;
    const detailMessage =
      detail && typeof detail === "object"
        ? (detail as Record<string, unknown>).message
        : undefined;
    const message =
      record?.message ?? detailMessage ?? detail ?? `Request failed (${response.status})`;
    throw new ApiError(
      typeof message === "string" ? message : JSON.stringify(message),
      response.status,
      typeof record?.code === "string" ? (record.code as components["schemas"]["ErrorCode"]) : null,
      typeof record?.hint === "string" ? record.hint : null,
      typeof record?.request_id === "string" ? record.request_id : null,
    );
  }
  return body as T;
}

export const backend = {
  reportClientError: (report: {
    kind: "error" | "unhandledrejection" | "component" | "chunk";
    name: string;
    surface: string;
  }) =>
    api<{ accepted: boolean }>("/diagnostics/client-error", {
      method: "POST",
      body: JSON.stringify(report),
    }),
  bootstrap: () => api<Bootstrap>("/bootstrap"),
  saveSettings: (settings: AppSettings) =>
    api<AppSettings>("/settings", { method: "PUT", body: JSON.stringify(settings) }),
  permissionSettings: () => api<PermissionSettings>("/settings/permissions"),
  savePermissionSettings: (
    defaults: PermissionMap,
    options: Omit<PermissionSettings, "defaults"> = {},
  ) =>
    api<PermissionSettings>("/settings/permissions", {
      method: "PUT",
      body: JSON.stringify({ ...options, defaults }),
    }),
  saveMemorySecret: (apiKey: string, clearApiKey = false) =>
    api<AppSettings>("/settings/memory-secret", {
      method: "PUT",
      body: JSON.stringify({
        ...(apiKey ? { api_key: apiKey } : {}),
        clear_api_key: clearApiKey,
      }),
    }),
  testMemory: () => api<MemoryHealth>("/memory/test", { method: "POST" }, 300_000),
  createProvider: (value: ProviderProfileCreateInput) =>
    api<ProviderProfile>("/providers", { method: "POST", body: JSON.stringify(value) }),
  updateProvider: (id: string, value: ProviderProfileUpdateInput) =>
    api<ProviderProfile>(`/providers/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  deleteProvider: (id: string) =>
    api<ProviderProfile>(`/providers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testProvider: (id: string) =>
    api<ProviderTestResult>(
      `/providers/${encodeURIComponent(id)}/test`,
      { method: "POST" },
      RUNTIME_START_TIMEOUT_MS,
    ),
  models: async (id: string) =>
    (
      await api<{ models: ModelInfo[] }>(
        `/providers/${encodeURIComponent(id)}/models`,
        {},
        RUNTIME_START_TIMEOUT_MS,
      )
    ).models,
  providerCatalog: async () =>
    (await api<{ presets: ProviderCatalogPreset[] }>("/providers/catalog")).presets,
  providerRuntime: (id: string) =>
    api<ProviderRuntimeStatus>(`/providers/${encodeURIComponent(id)}/runtime`),
  startProviderRuntime: (id: string) =>
    api<ProviderRuntimeStatus>(
      `/providers/${encodeURIComponent(id)}/runtime/start`,
      {
        method: "POST",
      },
      RUNTIME_START_TIMEOUT_MS,
    ),
  stopProviderRuntime: (id: string) =>
    api<ProviderRuntimeStatus>(`/providers/${encodeURIComponent(id)}/runtime/stop`, {
      method: "POST",
    }),
  restartProviderRuntime: (id: string) =>
    api<ProviderRuntimeStatus>(
      `/providers/${encodeURIComponent(id)}/runtime/restart`,
      {
        method: "POST",
      },
      RUNTIME_START_TIMEOUT_MS,
    ),
  providerRuntimeLogs: (id: string, limit = 300) =>
    api<{ provider_id: string; lines: string[] }>(
      `/providers/${encodeURIComponent(id)}/runtime/logs?limit=${limit}`,
    ),
  pullOllamaModel: (id: string, model: string) =>
    api<OperationRecord>(
      `/providers/${encodeURIComponent(id)}/models/pull`,
      {
        method: "POST",
        body: JSON.stringify({ model }),
      },
      90_000,
    ),
  operation: (id: string) => api<OperationRecord>(`/operations/${encodeURIComponent(id)}`),
  cancelOperation: (id: string) =>
    api<OperationRecord>(`/operations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  operations: async (providerId?: string) =>
    (
      await api<{ operations: OperationRecord[] }>(
        `/operations${providerId ? `?provider_id=${encodeURIComponent(providerId)}` : ""}`,
      )
    ).operations,
  searchProfiles: async () =>
    (await api<{ search_profiles: SearchProfile[] }>("/search-profiles")).search_profiles,
  getSearchProfile: (id: string) =>
    api<SearchProfile>(`/search-profiles/${encodeURIComponent(id)}`),
  createSearchProfile: (value: SearchProfileCreateInput) =>
    api<SearchProfile>("/search-profiles", { method: "POST", body: JSON.stringify(value) }),
  updateSearchProfile: (id: string, value: SearchProfileUpdateInput) =>
    api<SearchProfile>(`/search-profiles/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  deleteSearchProfile: (id: string) =>
    api<SearchProfile>(`/search-profiles/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testSearchProfile: (id: string) =>
    api<SearchProfileTestResult>(`/search-profiles/${encodeURIComponent(id)}/test`, {
      method: "POST",
    }),
  createWorkspace: (value: Record<string, unknown>) =>
    api<WorkspaceProfile>("/workspaces", { method: "POST", body: JSON.stringify(value) }),
  updateWorkspace: (id: string, value: Record<string, unknown>) =>
    api<WorkspaceProfile>(`/workspaces/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  workspacePermissions: (id: string) =>
    api<{
      workspace_id: string;
      preset: string;
      defaults: PermissionMap;
      overrides: Partial<PermissionMap>;
      resolved: PermissionMap;
    }>(`/workspaces/${encodeURIComponent(id)}/permissions`),
  saveWorkspacePermissions: (id: string, overrides: Partial<PermissionMap>) =>
    api<{
      workspace_id: string;
      preset: string;
      defaults: PermissionMap;
      overrides: Partial<PermissionMap>;
      resolved: PermissionMap;
    }>(`/workspaces/${encodeURIComponent(id)}/permissions`, {
      method: "PUT",
      body: JSON.stringify({ overrides }),
    }),
  deleteWorkspace: (id: string) =>
    api<WorkspaceProfile>(`/workspaces/${encodeURIComponent(id)}`, { method: "DELETE" }),
  workspaceTree: (id: string) =>
    api<{ root: string; entries: WorkspaceTreeNode[] }>(
      `/workspaces/${encodeURIComponent(id)}/tree?depth=4`,
    ),
  readFile: (id: string, path: string) =>
    api<{ path: string; content: string; sha256: string; language: string }>(
      `/workspaces/${encodeURIComponent(id)}/file?path=${encodeURIComponent(path)}`,
    ),
  saveFile: (id: string, value: { path: string; content: string; expected_sha256: string }) =>
    api<{ path: string; sha256: string; saved: boolean }>(
      `/workspaces/${encodeURIComponent(id)}/file`,
      { method: "PUT", body: JSON.stringify(value) },
    ),
  createWorkspaceEntry: (id: string, value: { path: string; kind: "file" | "directory" }) =>
    api<{ path: string; kind: "file" | "directory"; created: boolean }>(
      `/workspaces/${encodeURIComponent(id)}/entry`,
      { method: "POST", body: JSON.stringify(value) },
    ),
  renameWorkspaceEntry: (id: string, value: { path: string; new_path: string }) =>
    api<{ path: string; previous_path?: string; renamed: boolean }>(
      `/workspaces/${encodeURIComponent(id)}/entry/rename`,
      { method: "POST", body: JSON.stringify(value) },
    ),
  deleteWorkspaceEntry: (id: string, path: string) =>
    api<{ path: string; kind: "file" | "directory"; removed: number; deleted: boolean }>(
      `/workspaces/${encodeURIComponent(id)}/entry?path=${encodeURIComponent(path)}`,
      { method: "DELETE" },
    ),
  searchWorkspace: (id: string, query: string) =>
    api<{ matches: { path: string; line: number; preview: string }[] }>(
      `/workspaces/${encodeURIComponent(id)}/search?q=${encodeURIComponent(query)}`,
    ),
  git: (id: string) =>
    api<{ available: boolean; branch: string | null; status: string[]; error: string | null }>(
      `/workspaces/${encodeURIComponent(id)}/git`,
    ),
  // The code graph (ADR-029): built locally in app data and kept current by a
  // watcher. Queries answer 409 `graph_building` until the first build lands.
  codeGraphStatus: (id: string) =>
    api<CodeGraphStatus>(`/workspaces/${encodeURIComponent(id)}/codegraph/status`),
  rebuildCodeGraph: (id: string) =>
    api<CodeGraphStatus>(`/workspaces/${encodeURIComponent(id)}/codegraph/build`, {
      method: "POST",
    }),
  codeGraphSearch: async (id: string, query: string, limit = 20) =>
    (
      await api<{ results: GraphNodeRef[] }>(
        `/workspaces/${encodeURIComponent(id)}/codegraph/search?q=${encodeURIComponent(query)}&limit=${limit}`,
      )
    ).results,
  codeGraphNode: (id: string, node: string) =>
    api<CodeGraphDetails>(
      `/workspaces/${encodeURIComponent(id)}/codegraph/node?id=${encodeURIComponent(node)}`,
    ),
  codeGraphView: (
    id: string,
    options: {
      level?: CodeGraphLevel;
      focus?: string;
      depth?: number;
      hide?: CodeGraphHidden[];
      limit?: number;
    } = {},
  ) => {
    const query = new URLSearchParams();
    if (options.level) query.set("level", options.level);
    if (options.focus) query.set("focus", options.focus);
    if (options.depth !== undefined) query.set("depth", String(options.depth));
    if (options.limit !== undefined) query.set("limit", String(options.limit));
    for (const hidden of options.hide ?? []) query.append("hide", hidden);
    const suffix = query.toString();
    return api<CodeGraphView>(
      `/workspaces/${encodeURIComponent(id)}/codegraph/view${suffix ? `?${suffix}` : ""}`,
      {},
      60_000,
    );
  },
  codeGraphPath: async (id: string, source: string, target: string) =>
    (
      await api<{ hops: GraphHop[] }>(
        `/workspaces/${encodeURIComponent(id)}/codegraph/path?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}`,
      )
    ).hops,
  codeGraphImpact: (id: string, node: string) =>
    api<CodeGraphImpact>(
      `/workspaces/${encodeURIComponent(id)}/codegraph/impact?id=${encodeURIComponent(node)}`,
    ),
  /** What depends on any of these files: the blast radius of a set of edits. */
  codeGraphImpactOfFiles: (id: string, paths: string[]) =>
    api<CodeGraphImpact>(`/workspaces/${encodeURIComponent(id)}/codegraph/impact`, {
      method: "POST",
      body: JSON.stringify({ paths }),
    }),
  /** Why two drawn nodes connect: imports with their names, calls, lines. */
  codeGraphEdge: (id: string, source: string, target: string) =>
    api<CodeGraphEdgeDetails>(
      `/workspaces/${encodeURIComponent(id)}/codegraph/edge?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}`,
    ),
  codeGraphInsights: (id: string) =>
    api<CodeGraphInsights>(`/workspaces/${encodeURIComponent(id)}/codegraph/insights`, {}, 60_000),
  codeGraphOverview: (id: string) =>
    api<CodeGraphOverview>(`/workspaces/${encodeURIComponent(id)}/codegraph/overview`, {}, 60_000),
  codeGraphModule: (id: string, path: string) =>
    api<CodeGraphModule>(
      `/workspaces/${encodeURIComponent(id)}/codegraph/module?path=${encodeURIComponent(path)}`,
    ),
  codeGraphExport: (id: string) =>
    api<CodeGraphExport>(`/workspaces/${encodeURIComponent(id)}/codegraph/export`, {}, 60_000),
  /** GraphML is XML, not JSON, so it is read as a blob rather than through `api`. */
  codeGraphGraphml: async (id: string): Promise<Blob> => {
    const token = await authToken();
    const bounded = boundedSignal(null, 60_000);
    try {
      const response = await fetch(
        `/api/v1/workspaces/${encodeURIComponent(id)}/codegraph/export?format=graphml`,
        {
          headers: token ? { authorization: `Bearer ${token}` } : {},
          cache: "no-store",
          signal: bounded.signal,
        },
      );
      if (!response.ok) throw new Error(`GraphML export failed (${response.status})`);
      return await response.blob();
    } finally {
      bounded.cleanup();
    }
  },
  documents: async () => (await api<{ documents: LibraryDocument[] }>("/documents")).documents,
  addDocument: (value: DocumentCreateInput) =>
    // Indexing runs inside the request: the first document also downloads the
    // embedding model, which can take minutes on a slow connection, so this
    // gets a far longer deadline than an ordinary call.
    api<LibraryDocument>("/documents", { method: "POST", body: JSON.stringify(value) }, 600_000),
  reindexDocument: (id: string, value: { content_base64: string; media_type?: string }) =>
    // Same deadline as the upload: a retry after a failed model download has
    // the same download still ahead of it.
    api<LibraryDocument>(
      `/documents/${encodeURIComponent(id)}/reindex`,
      { method: "POST", body: JSON.stringify(value) },
      600_000,
    ),
  documentChunks: async (id: string) =>
    (await api<{ chunks: LibraryChunk[] }>(`/documents/${encodeURIComponent(id)}/chunks`)).chunks,
  deleteDocument: (id: string) =>
    api<void>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  instructions: (id: string) =>
    api<{ instructions: { path: string; content: string }[] }>(
      `/workspaces/${encodeURIComponent(id)}/instructions`,
    ),
  createSession: (value: Record<string, unknown>) =>
    api<SessionSummary>("/sessions", { method: "POST", body: JSON.stringify(value) }),
  sessions: async () => (await api<{ sessions: SessionSummary[] }>("/sessions")).sessions,
  session: (id: string) => api<SessionSummary>(`/sessions/${encodeURIComponent(id)}`),
  runs: async (status?: string) =>
    (
      await api<{ runs: RunRecord[] }>(
        `/runs${status ? `?status=${encodeURIComponent(status)}` : ""}`,
      )
    ).runs,
  runEvents: async (runId: string, afterSequence = -1) =>
    (
      await api<{ events: Record<string, unknown>[] }>(
        `/runs/${encodeURIComponent(runId)}/events?after_sequence=${afterSequence}`,
      )
    ).events,
  runUsage: (runId: string) => api<UsageReport>(`/runs/${encodeURIComponent(runId)}/usage`),
  sessionUsage: (sessionId: string) =>
    api<UsageReport>(`/sessions/${encodeURIComponent(sessionId)}/usage`),
  messageUsage: (sessionId: string, messageSeq: number) =>
    api<UsageReport>(`/sessions/${encodeURIComponent(sessionId)}/messages/${messageSeq}/usage`),
  cancelRun: (runId: string) =>
    api<{ accepted: boolean; status: string; run_id: string }>(
      `/runs/${encodeURIComponent(runId)}/cancel`,
      { method: "POST" },
    ),
  updateSession: (
    id: string,
    value: {
      title?: string;
      provider_id?: string | null;
      workspace_id?: string | null;
      permission_mode?: PermissionMode;
      tool_permissions?: ToolPermissionMap;
      pinned?: boolean;
      project_id?: string | null;
      settings?: ConversationSettings | null;
    },
  ) =>
    api<SessionSummary>(`/sessions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(value),
    }),
  /** `undoable` hides the conversation for a short window instead of erasing it. */
  deleteSession: (id: string, options: { undoable?: boolean } = {}) =>
    api<{ status: string; restorable_until?: number }>(
      `/sessions/${encodeURIComponent(id)}${options.undoable ? "?undoable=true" : ""}`,
      { method: "DELETE" },
    ),
  restoreSession: (id: string) =>
    api<{ status: string }>(`/sessions/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  searchConversations: async (query: string, mode?: string) =>
    (
      await api<{ results: SearchResult[] }>(
        `/search?q=${encodeURIComponent(query)}${mode ? `&mode=${encodeURIComponent(mode)}` : ""}`,
      )
    ).results,
  exportSessionJson: (id: string) =>
    api<Record<string, unknown>>(`/sessions/${encodeURIComponent(id)}/export?format=json`),
  exportSessionMarkdown: async (id: string) => {
    const token = await authToken();
    const response = await fetch(`/api/v1/sessions/${encodeURIComponent(id)}/export?format=md`, {
      headers: {
        accept: "text/markdown",
        ...(token ? { authorization: `Bearer ${token}` } : {}),
      },
      cache: "no-store",
    });
    if (!response.ok) throw new Error(`Export failed (${response.status})`);
    return response.text();
  },
  importSession: (document: Record<string, unknown>) =>
    api<{ id: string; mode: string; title: string }>(
      "/sessions/import",
      { method: "POST", body: JSON.stringify({ document }) },
      120_000,
    ),
  projects: async () => (await api<{ projects: ProjectSummary[] }>("/projects")).projects,
  createProject: (value: { name: string; instructions?: string }) =>
    api<ProjectSummary>("/projects", { method: "POST", body: JSON.stringify(value) }),
  updateProject: (id: string, value: { name?: string; instructions?: string }) =>
    api<ProjectSummary>(`/projects/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(value),
    }),
  deleteProject: (id: string) =>
    api<null>(`/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),
  projectSessions: async (id: string) =>
    (
      await api<{ sessions: SessionSummary[] }>(
        `/sessions?project_id=${encodeURIComponent(id)}&limit=200`,
      )
    ).sessions,
  uploadAttachment: (value: {
    filename: string;
    media_type: string;
    content_base64: string;
    session_id?: string;
    project_id?: string;
  }) =>
    api<AttachmentInfo>("/attachments", { method: "POST", body: JSON.stringify(value) }, 120_000),
  sessionTurns: async (sessionId: string) =>
    (
      await api<{
        turns: { run_id: string | null; title: string; created_at: number; rolled_back: boolean }[];
      }>(`/sessions/${encodeURIComponent(sessionId)}/turns`)
    ).turns,
  rollbackTurn: (sessionId: string, runId: string) =>
    api<{
      status: string;
      run_id: string;
      restored: number;
      removed: string[];
      /** Left in place: behind a link, or held open by another program. */
      skipped?: string[];
    }>(
      `/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(runId)}/rollback`,
      { method: "POST" },
      120_000,
    ),
  createCanvas: (sessionId: string, value: { title: string; content: string; language: string }) =>
    api<ArtifactRecord>(`/sessions/${encodeURIComponent(sessionId)}/canvas`, {
      method: "POST",
      body: JSON.stringify(value),
    }),
  updateCanvas: (id: string, value: { content: string; title?: string }) =>
    api<ArtifactRecord>(`/canvas/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  deleteAttachment: (id: string) =>
    api<null>(`/attachments/${encodeURIComponent(id)}`, { method: "DELETE" }),
  projectAttachments: async (projectId: string) =>
    (
      await api<{ attachments: AttachmentInfo[] }>(
        `/projects/${encodeURIComponent(projectId)}/attachments`,
      )
    ).attachments,
  toolOutput: (runId: string, callId: string) =>
    api<components["schemas"]["ToolOutputResponse"]>(
      `/runs/${encodeURIComponent(runId)}/tool-calls/${encodeURIComponent(callId)}/output`,
    ),
  artifacts: async (sessionId: string) =>
    (
      await api<{ artifacts: ArtifactRecord[] }>(
        `/sessions/${encodeURIComponent(sessionId)}/artifacts`,
      )
    ).artifacts,
  revertCheckpoint: (sessionId: string, artifactId: string) =>
    api<{
      status: "reverted";
      artifact_id: string;
      path: string;
      sha256: string | null;
      deleted: boolean;
      metadata: Record<string, unknown>;
    }>(
      `/sessions/${encodeURIComponent(sessionId)}/checkpoints/${encodeURIComponent(artifactId)}/revert`,
      {
        method: "POST",
      },
    ),
  sources: async (sessionId: string) =>
    (await api<{ sources: ResearchSource[] }>(`/sessions/${encodeURIComponent(sessionId)}/sources`))
      .sources,
  notes: async (sessionId: string) =>
    (await api<{ notes: ResearchNote[] }>(`/sessions/${encodeURIComponent(sessionId)}/notes`))
      .notes,
  sourceDocuments: async (sessionId: string, sourceId: string) =>
    (
      await api<{ documents: ResearchDocument[] }>(
        `/sessions/${encodeURIComponent(sessionId)}/sources/${encodeURIComponent(sourceId)}/documents`,
      )
    ).documents,
  reportCitations: async (artifactId: string) =>
    (
      await api<{ citations: ReportCitation[] }>(
        `/reports/${encodeURIComponent(artifactId)}/citations`,
      )
    ).citations,
  /** Download a report, or (bibtex, ris) its sources for a reference manager. */
  exportReport: async (
    artifactId: string,
    format: "markdown" | "html" | "pdf" | "docx" | "bibtex" | "ris",
  ) => {
    const token = await authToken();
    const bounded = boundedSignal(null, 120_000);
    let response: Response;
    let payload!: Blob;
    try {
      response = await fetch(`/api/v1/reports/${encodeURIComponent(artifactId)}/export`, {
        method: "POST",
        headers: {
          accept:
            format === "pdf"
              ? "application/pdf"
              : format === "docx"
                ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                : "text/plain",
          "content-type": "application/json",
          ...(token ? { authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ format }),
        cache: "no-store",
        signal: bounded.signal,
      });
      if (!response.ok) throw new Error(`Report export failed (${response.status})`);
      payload = await response.blob();
    } catch (error) {
      if (bounded.signal.aborted) throw new Error("Report export timed out", { cause: error });
      throw error;
    } finally {
      bounded.cleanup();
    }
    const disposition = response.headers.get("content-disposition") ?? "";
    const extension = format === "markdown" ? "md" : format === "bibtex" ? "bib" : format;
    const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `research-report.${extension}`;
    const url = URL.createObjectURL(payload);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  },
  audit: (limit = 100) => api<{ entries: Record<string, unknown>[] }>(`/audit?limit=${limit}`),
  /** Add a public web page to the document library (SSRF-guarded server side). */
  addDocumentFromUrl: (url: string) =>
    api<LibraryDocument>(
      "/documents/url",
      { method: "POST", body: JSON.stringify({ url }) },
      120_000,
    ),
  /**
   * A site's icon as a data: URL, or null. Fetched with the auth header (an
   * <img> cannot send one) and inlined because the CSP allows data: images.
   */
  favicon: async (host: string): Promise<string | null> => {
    const cached = faviconCache.get(host);
    if (cached !== undefined) return cached;
    const pending = (async () => {
      const token = await authToken();
      const bounded = boundedSignal(null, 10_000);
      try {
        const response = await fetch(`/api/v1/favicon?host=${encodeURIComponent(host)}`, {
          headers: token ? { authorization: `Bearer ${token}` } : {},
          signal: bounded.signal,
        });
        if (response.status !== 200) return null;
        const blob = await response.blob();
        return await new Promise<string | null>((resolve) => {
          const reader = new FileReader();
          reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : null);
          reader.onerror = () => resolve(null);
          reader.readAsDataURL(blob);
        });
      } catch {
        // No icon is an ordinary outcome; the trace shows a generic glyph.
        return null;
      } finally {
        bounded.cleanup();
      }
    })();
    faviconCache.set(host, pending);
    return pending;
  },
};

const faviconCache = new Map<string, Promise<string | null>>();

export interface WorkspaceTreeNode {
  name: string;
  path: string;
  kind: "file" | "directory";
  children?: WorkspaceTreeNode[];
}
