import type {
  AccessGrant,
  AppSettings,
  Blocklist,
  Bootstrap,
  McpDiscovery,
  McpReviewInput,
  McpServer,
  McpServerCreateInput,
  McpServerUpdateInput,
  McpSignIn,
  Connector,
  ConnectorSignIn,
  ConnectorUpdateInput,
  ModelInfo,
  ModelRuntimeStatus,
  OperationRecord,
  ProviderProfile,
  ProviderProfileCreateInput,
  ProviderProfileUpdateInput,
  ProviderCatalogPreset,
  ProviderTestResult,
  LibraryChunk,
  LibraryDocument,
  MemoryHealth,
  SessionSummary,
  WorkspaceProfile,
  PermissionMap,
  PermissionMode,
  ToolPermissionMap,
  ArtifactRecord,
  DocumentCreateInput,
  CodeGraphDetails,
  CodeGraphEdgeDetails,
  CodeGraphHidden,
  CodeGraphImpact,
  CodeGraphInsights,
  CodeGraphLevel,
  CodeGraphModule,
  CodeGraphOverview,
  CodeGraphStatus,
  CodeGraphView,
  GraphNodeRef,
  ResearchDocument,
  ResearchNote,
  ResearchSource,
  ResearchUsage,
  RunRecord,
  UsagePeriod,
  UsageSummary,
  ReportCitation,
  SearchProfile,
  SearchProfileCreateInput,
  SearchProfileTestResult,
  SearchProfileUpdateInput,
  ConversationSettings,
  ProjectOrigin,
  ProjectSummary,
  SearchResult,
  SkillList,
} from "./types";
import { readableTitle } from "../lib/sessionTitle";
import type { components } from "./generated";
import type { AttachmentInfo, RestoredMessage } from "../ws/events";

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
    tokenPromise =
      window.flowDesktop?.getAuthToken?.().catch(() => {
        // Asked again next time: kept, one failed call left every later
        // request without its token until the window was reloaded.
        tokenPromise = null;
        return null;
      }) ?? Promise.resolve(null);
  }
  return tokenPromise;
}

const DEFAULT_API_TIMEOUT_MS = 30_000;

/**
 * Anything that can wait on a model loading into memory.
 *
 * A connection test streams a real reply, and a local model read from disk on
 * the CPU can take minutes on a cold start. The client used to abort a test at
 * 90s, reporting a client-side timeout while the server was still doing exactly
 * what it was asked to; this stays above the server's own deadlines so its
 * specific error wins the race.
 */
const MODEL_LOAD_TIMEOUT_MS = 200_000;
/** A server's first start can install or download (npx, uvx). */
const MCP_DISCOVER_TIMEOUT_MS = 120_000;
/** The backend waits up to five minutes for the browser sign-in; a little more here. */
const MCP_SIGN_IN_TIMEOUT_MS = 330_000;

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

/** What went wrong, in the server's own words where it gave any. */
function apiError(status: number, body: unknown, fallback: string): ApiError {
  const record = body && typeof body === "object" ? (body as Record<string, unknown>) : null;
  const detail = record?.detail;
  const detailMessage =
    detail && typeof detail === "object" ? (detail as Record<string, unknown>).message : undefined;
  const message = record?.message ?? detailMessage ?? detail ?? `${fallback} (${status})`;
  return new ApiError(
    typeof message === "string" ? message : JSON.stringify(message),
    status,
    typeof record?.code === "string" ? (record.code as components["schemas"]["ErrorCode"]) : null,
    typeof record?.hint === "string" ? record.hint : null,
    typeof record?.request_id === "string" ? record.request_id : null,
  );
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
  if (!response.ok) throw apiError(response.status, body, "Request failed");
  return body as T;
}

/** Every row of a task list, page after page, newest first. */
async function everySession(filter: string): Promise<SessionSummary[]> {
  const rows: SessionSummary[] = [];
  let after = "";
  for (;;) {
    const page = await api<{
      sessions: SessionSummary[];
      next_cursor?: number | null;
      next_cursor_id?: string | null;
    }>(`/sessions?${filter}&limit=200${after}`);
    rows.push(...page.sessions.map(readableTitle));
    if (page.next_cursor == null || page.next_cursor_id == null) return rows;
    after = `&cursor=${page.next_cursor}&cursor_id=${encodeURIComponent(page.next_cursor_id)}`;
  }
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
  bootstrap: async () => {
    const value = await api<Bootstrap>("/bootstrap");
    return { ...value, sessions: value.sessions.map(readableTitle) };
  },
  settings: () => api<AppSettings>("/settings"),
  /** Saves them whole. Outside Settings, use `changeSettings` (store/app.ts). */
  saveSettings: (settings: AppSettings) =>
    api<AppSettings>("/settings", { method: "PUT", body: JSON.stringify(settings) }),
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
      MODEL_LOAD_TIMEOUT_MS,
    ),
  models: async (id: string) =>
    (
      await api<{ models: ModelInfo[] }>(
        `/providers/${encodeURIComponent(id)}/models`,
        {},
        MODEL_LOAD_TIMEOUT_MS,
      )
    ).models,
  providerRuntime: (id: string) =>
    api<ModelRuntimeStatus>(`/providers/${encodeURIComponent(id)}/runtime`),
  loadModel: (id: string) =>
    api<ModelRuntimeStatus>(
      `/providers/${encodeURIComponent(id)}/runtime/load`,
      { method: "POST" },
      MODEL_LOAD_TIMEOUT_MS,
    ),
  unloadModel: (id: string) =>
    api<ModelRuntimeStatus>(`/providers/${encodeURIComponent(id)}/runtime/unload`, {
      method: "POST",
    }),
  providerRuntimeLogs: (id: string, limit = 200) =>
    api<{ provider_id: string; lines: string[] }>(
      `/providers/${encodeURIComponent(id)}/runtime/logs?limit=${limit}`,
    ),
  providerCatalog: async () =>
    (await api<{ presets: ProviderCatalogPreset[] }>("/providers/catalog")).presets,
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
  workspaceCommands: (id: string) =>
    api<{ commands: { name: string; description: string; body: string }[] }>(
      `/workspaces/${encodeURIComponent(id)}/commands`,
    ),
  workspaceTree: (id: string) =>
    api<{ root: string; entries: WorkspaceTreeNode[] }>(
      `/workspaces/${encodeURIComponent(id)}/tree?depth=32`,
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
  createSession: async (value: Record<string, unknown>) =>
    readableTitle(
      await api<SessionSummary>("/sessions", { method: "POST", body: JSON.stringify(value) }),
    ),
  /** The newest 200. `inProject: false` leaves out those that live in a project. */
  sessions: async (options: { inProject?: boolean } = {}) =>
    (
      await api<{ sessions: SessionSummary[] }>(
        `/sessions?limit=200${options.inProject === undefined ? "" : `&in_project=${options.inProject}`}`,
      )
    ).sessions.map(readableTitle),
  /** Every task of a mode, however long the history. */
  allSessions: (mode: "work" | "coding") => everySession(`mode=${mode}`),
  /** One task's row, without its messages. */
  session: async (id: string) =>
    readableTitle(await api<SessionSummary>(`/sessions/${encodeURIComponent(id)}?history=false`)),
  /** One task with the messages of the branch it shows, to read without a connection. */
  transcript: async (id: string) =>
    readableTitle(
      await api<SessionSummary & { history: RestoredMessage[] }>(
        `/sessions/${encodeURIComponent(id)}`,
      ),
    ),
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
  /** Settings → Usage: tokens by mode, Ollama and the API apart. */
  usageSummary: (period: UsagePeriod) =>
    api<UsageSummary>(`/usage/summary?period=${encodeURIComponent(period)}`),
  researchRunsUsage: (limit = 20) => api<ResearchUsage>(`/usage/research-runs?limit=${limit}`),
  cancelRun: (runId: string) =>
    api<{ accepted: boolean; status: string; run_id: string }>(
      `/runs/${encodeURIComponent(runId)}/cancel`,
      { method: "POST" },
    ),
  updateSession: async (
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
    readableTitle(
      await api<SessionSummary>(`/sessions/${encodeURIComponent(id)}`, {
        method: "PATCH",
        body: JSON.stringify(value),
      }),
    ),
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
    ).results.map(readableTitle),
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
    if (!response.ok) {
      throw apiError(response.status, await response.json().catch(() => null), "Export failed");
    }
    return response.text();
  },
  /** A whole conversation as a document to read; Markdown and JSON are above. */
  exportSessionDocument: async (id: string, format: "docx" | "pdf" | "html") => {
    const token = await authToken();
    const response = await fetch(
      `/api/v1/sessions/${encodeURIComponent(id)}/export?format=${format}`,
      { headers: token ? { authorization: `Bearer ${token}` } : {}, cache: "no-store" },
    );
    if (!response.ok) {
      throw apiError(response.status, await response.json().catch(() => null), "Export failed");
    }
    return response.blob();
  },
  importSession: (document: Record<string, unknown>) =>
    api<{ id: string; mode: string; title: string }>(
      "/sessions/import",
      { method: "POST", body: JSON.stringify({ document }) },
      120_000,
    ),
  // Work's apps (3.0): kept grants, the blocklist and MCP servers.
  accessGrants: async () => (await api<{ grants: AccessGrant[] }>("/apps/access/grants")).grants,
  revokeAccessGrant: (id: string) =>
    api<void>(`/apps/access/grants/${encodeURIComponent(id)}`, { method: "DELETE" }),
  accessBlocklist: () => api<Blocklist>("/apps/access/blocklist"),
  skills: () => api<SkillList>("/apps/skills"),
  mcpServers: async () => (await api<{ servers: McpServer[] }>("/apps/mcp/servers")).servers,
  addMcpServer: (value: McpServerCreateInput) =>
    api<McpServer>("/apps/mcp/servers", { method: "POST", body: JSON.stringify(value) }),
  /** Starts the server, lists its tools and stops it: allow for a slow start. */
  discoverMcpServer: (id: string) =>
    api<McpDiscovery>(
      `/apps/mcp/servers/${encodeURIComponent(id)}/discover`,
      { method: "POST" },
      MCP_DISCOVER_TIMEOUT_MS,
    ),
  /** Waits while the user signs in in their browser: up to five minutes. */
  signInMcpServer: (id: string) =>
    api<McpSignIn>(
      `/apps/mcp/servers/${encodeURIComponent(id)}/sign-in`,
      { method: "POST" },
      MCP_SIGN_IN_TIMEOUT_MS,
    ),
  updateMcpServer: (id: string, value: McpServerUpdateInput) =>
    api<McpServer>(`/apps/mcp/servers/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  deleteMcpServer: (id: string) =>
    api<void>(`/apps/mcp/servers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reviewMcpServer: (id: string, value: McpReviewInput) =>
    api<McpServer>(`/apps/mcp/servers/${encodeURIComponent(id)}/review`, {
      method: "POST",
      body: JSON.stringify(value),
    }),
  connectors: async () => (await api<{ connectors: Connector[] }>("/apps/connectors")).connectors,
  updateConnector: (id: string, value: ConnectorUpdateInput) =>
    api<Connector>(`/apps/connectors/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(value),
    }),
  /** Waits while the user signs in in their browser: up to five minutes. */
  signInConnector: (id: string) =>
    api<ConnectorSignIn>(
      `/apps/connectors/${encodeURIComponent(id)}/sign-in`,
      { method: "POST" },
      MCP_SIGN_IN_TIMEOUT_MS,
    ),
  signOutConnector: (id: string) =>
    api<Connector>(`/apps/connectors/${encodeURIComponent(id)}/sign-out`, { method: "POST" }),
  projects: async () => (await api<{ projects: ProjectSummary[] }>("/projects")).projects,
  createProject: (value: { name: string; instructions?: string; origin_mode?: ProjectOrigin }) =>
    api<ProjectSummary>("/projects", { method: "POST", body: JSON.stringify(value) }),
  updateProject: (id: string, value: { name?: string; instructions?: string }) =>
    api<ProjectSummary>(`/projects/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(value),
    }),
  deleteProject: (id: string) =>
    api<null>(`/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),
  projectSessions: (id: string) => everySession(`project_id=${encodeURIComponent(id)}`),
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
  previewRewind: (sessionId: string, seq: number) =>
    api<{
      restore: string[];
      remove: string[];
      changed_since: string[];
      left_out?: string[];
    }>(`/sessions/${encodeURIComponent(sessionId)}/rewind-preview?seq=${seq}`, undefined, 120_000),
  previewRollback: (sessionId: string, runId: string) =>
    api<{
      restore: string[];
      remove: string[];
      /** Changed after the turn ended, and lost if it is rolled back. */
      changed_since: string[];
      /** Kept as they are: the snapshot does not hold them. */
      left_out?: string[];
    }>(
      `/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(runId)}/rollback-preview`,
      undefined,
      120_000,
    ),
  rollbackTurn: (sessionId: string, runId: string) =>
    api<{
      status: string;
      run_id: string;
      restored: number;
      removed: string[];
      /** Left in place: behind a link, or held open by another program. */
      skipped?: string[];
      left_out?: string[];
      undo_commit?: string | null;
    }>(
      `/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(runId)}/rollback`,
      { method: "POST" },
      120_000,
    ),
  previewUndoRollback: (sessionId: string, runId: string) =>
    api<{ restore: string[]; remove: string[]; changed_since: string[]; left_out: string[] }>(
      `/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(runId)}/undo-rollback-preview`,
      undefined,
      120_000,
    ),
  undoRollback: (sessionId: string, runId: string) =>
    api<{
      status: string;
      run_id: string;
      restored: number;
      removed: string[];
      skipped: string[];
      left_out: string[];
    }>(
      `/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(runId)}/undo-rollback`,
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
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        throw apiError(response.status, body, "Report export failed");
      }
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
