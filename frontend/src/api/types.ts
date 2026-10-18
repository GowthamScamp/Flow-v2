export type ProviderKind = "ollama" | "openrouter" | "vllm" | "anthropic" | "openai_compatible";
export type SearchProfileKind =
  "tavily" | "searxng" | "perplexica" | "duckduckgo" | "exa" | "brave";

/** Which corpora Perplexica searches. Other providers have no corpus concept. */
export type SearchSource = "web" | "academic" | "discussions";
export type SearchOptimizationMode = "speed" | "balanced" | "quality";
export type SearchProfileHealth = "unknown" | "healthy" | "unhealthy";
export type PermissionMode = "supervised" | "strict" | "auto_edit" | "full";
export type PermissionDecision = "allow" | "ask" | "deny";
export type PermissionCapability =
  | "filesystem_read"
  | "filesystem_write"
  | "filesystem_delete"
  | "terminal_access"
  | "shell_commands"
  | "code_execution"
  | "package_installation"
  | "git_read"
  | "git_write"
  | "git_remote"
  | "browser_automation"
  | "mcp_servers"
  | "external_apis"
  | "local_models";
export type PermissionMap = Record<PermissionCapability, PermissionDecision>;
export type ToolPermissionMap = Record<string, PermissionDecision>;
/** USD per million tokens. Decimal strings preserve the backend price snapshot. */
export interface PriceRates {
  input: number | string;
  output: number | string;
  cache_read?: number | string | null;
  cache_write?: number | string | null;
  /** Some models bill a whole call at other rates past this prompt size. */
  long_prompt_above?: number | null;
  long_prompt?: PriceRates | null;
}
export interface UsageTotals {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  reasoning_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  estimated_tokens: number;
  unknown_usage_calls: number;
  cost_usd: string;
  unknown_cost_calls: number;
  cost_estimated: boolean;
}
export interface ModelCallRecord {
  id: string;
  run_id: string | null;
  session_id: string | null;
  message_seq: number | null;
  provider_id: string | null;
  model: string;
  purpose: "conversation" | "compaction" | "title" | "worker" | "evaluation";
  started_at: number;
  duration_ms: number;
  outcome: "completed" | "failed" | "cancelled";
  prompt_tokens: number | null;
  completion_tokens: number | null;
  reasoning_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  estimated_prompt_tokens: number;
  estimated_completion_tokens: number;
  cost_usd: string | null;
  cost_estimated: boolean;
  price_source: string;
  prices: PriceRates | null;
}
export interface UsageReport {
  totals: UsageTotals;
  calls: ModelCallRecord[];
  has_more: boolean;
}
export interface PermissionSettings {
  defaults: PermissionMap;
  tool_overrides?: ToolPermissionMap;
  workspace_tools?: Record<string, ToolPermissionMap>;
  tool_timeout_seconds?: number;
  approval_timeout_seconds?: number;
  /** Full-auto command prefixes; others ask first when this is non-empty. */
  command_allowlist?: string[];
  /** Run the project's checks after a turn that edited files. */
  auto_verify?: boolean;
  auto_verify_rounds?: number;
  /** Per-workspace check commands replacing the detected ones. */
  verify_commands?: Record<string, string[]>;
}
export type ResearchBasis =
  "model_knowledge" | "externally_verified" | "mixed" | "verification_unavailable";
export type ThemeMode = "light" | "dark" | "system";
/** Palette family. Orthogonal to light/dark and to the accent. */
export type ThemeFamily = "flow" | "aurora" | "forest" | "sand" | "mono";
/** Interactive hue. "default" defers to whatever the family sets. */
export type ThemeAccent = "default" | "blue" | "violet" | "teal" | "amber" | "rose";

export type ReasoningEffort = "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";
export interface ReasoningOptions {
  effort?: ReasoningEffort | null;
  thinking_budget?: number | null;
}
export interface ProviderCapabilities {
  tool_calling: boolean | null;
  vision: boolean | null;
  json_mode: boolean | null;
  reasoning?: boolean | null;
  reasoning_mandatory?: boolean | null;
  pdf?: boolean | null;
  reasoning_efforts?: ReasoningEffort[] | null;
  thinking_budget?: boolean | null;
  context_window?: number | null;
  max_output_tokens?: number | null;
  raw: string[];
}

export interface ProviderProfile {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  model: string;
  context_window: number;
  max_output_tokens: number;
  temperature: number;
  capabilities: ProviderCapabilities;
  reasoning?: ReasoningOptions | null;
  runtime: VllmRuntimeConfig | null;
  enabled: boolean;
  last_health: "unknown" | "healthy" | "unhealthy";
  last_error: string | null;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
  api_key_configured: boolean;
  api_key_masked: string | null;
}

export interface VllmRuntimeConfig {
  mode: "managed" | "external";
  model_path: string | null;
  served_model_name: string;
  chat_template_path: string | null;
  tool_call_parser: string | null;
  reasoning_parser: string | null;
  tensor_parallel_size: number;
  gpu_memory_utilization: number;
  wsl_distribution: string | null;
}

export interface ProviderProfileCreateInput {
  id?: string;
  name: string;
  kind: ProviderKind;
  base_url?: string;
  model?: string;
  api_key?: string;
  context_window?: number;
  max_output_tokens?: number;
  temperature?: number;
  capabilities?: ProviderCapabilities;
  reasoning?: ReasoningOptions | null;
  runtime?: VllmRuntimeConfig;
  enabled?: boolean;
}

export interface ProviderProfileUpdateInput {
  name?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
  clear_api_key?: boolean;
  context_window?: number;
  max_output_tokens?: number;
  temperature?: number;
  capabilities?: ProviderCapabilities;
  reasoning?: ReasoningOptions | null;
  runtime?: VllmRuntimeConfig;
  enabled?: boolean;
}

export interface WorkspaceProfile {
  id: string;
  name: string;
  path: string;
  permission_mode: PermissionMode;
  execution_profile: "no_exec" | "docker" | "trusted_host";
  trusted: boolean;
  research_enabled: boolean;
  permission_overrides: Partial<PermissionMap>;
}

export interface SearchProfile {
  id: string;
  name: string;
  kind: SearchProfileKind;
  base_url: string;
  max_results: number;
  timeout_seconds: number;
  chat_provider: string | null;
  chat_model: string | null;
  embedding_provider: string | null;
  embedding_model: string | null;
  optimization_mode: SearchOptimizationMode;
  sources: SearchSource[];
  system_instructions: string | null;
  enabled: boolean;
  last_health: SearchProfileHealth;
  last_error: string | null;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
  api_key_configured: boolean;
  api_key_masked: string | null;
}

export interface SearchProfileCreateInput {
  id?: string;
  name: string;
  kind: SearchProfileKind;
  base_url?: string;
  api_key?: string;
  max_results?: number;
  timeout_seconds?: number;
  chat_provider?: string;
  chat_model?: string;
  embedding_provider?: string;
  embedding_model?: string;
  optimization_mode?: SearchOptimizationMode;
  sources?: SearchSource[];
  system_instructions?: string;
  enabled?: boolean;
}

export interface SearchProfileUpdateInput {
  name?: string;
  base_url?: string;
  api_key?: string;
  clear_api_key?: boolean;
  max_results?: number;
  timeout_seconds?: number;
  chat_provider?: string;
  chat_model?: string;
  embedding_provider?: string;
  embedding_model?: string;
  optimization_mode?: SearchOptimizationMode;
  sources?: SearchSource[];
  system_instructions?: string;
  enabled?: boolean;
}

/** One file in the chat document library. */
export interface LibraryDocument {
  id: string;
  title: string;
  source: string;
  media_type: string;
  byte_size: number;
  /** pending → indexing → ready, or failed with a reason. */
  status: "pending" | "indexing" | "ready" | "failed";
  error: string | null;
  chunk_count: number;
  created_at: number;
  updated_at: number;
}

export interface LibraryChunk {
  id: string;
  ordinal: number;
  text: string;
}

export interface DocumentCreateInput {
  filename: string;
  content_base64: string;
  media_type?: string;
}

export interface SearchProfileTestResult {
  ok: boolean;
  search_profile_id: string;
  checked_at: string;
  message: string;
  result_count: number;
  profile: SearchProfile;
}

export interface AppSettings {
  schema_version: number;
  onboarding_completed: boolean;
  selected_provider_id: string | null;
  selected_workspace_id: string | null;
  default_permission_mode: PermissionMode;
  permissions: PermissionSettings;
  agent: {
    compaction_provider_id?: string | null;
    pricing_overrides?: Record<string, PriceRates>;
    max_turns: number;
    context_window: number;
    max_output_tokens: number;
    retry_count: number;
  };
  research: {
    selected_search_profile_id: string | null;
    search_backend:
      "disabled" | "tavily" | "searxng" | "perplexica" | "duckduckgo" | "exa" | "brave";
    searxng_base_url: string | null;
    max_sources: number;
    fetch_timeout_seconds: number;
    fallback_enabled: boolean;
    fallback_cooldown_seconds: number;
    default_preset: "quick" | "standard" | "deep";
    review_plan: boolean;
    clarify: boolean;
    worker_provider_id: string | null;
  };
  code_graph: {
    enabled: boolean;
    auto_update: boolean;
    /** Give the coding agent a compact map of the repository at the start. */
    repo_map: boolean;
  };
  privacy: {
    retain_history: boolean;
    history_retention_days: number;
    audit_enabled: boolean;
    audit_retention_days: number;
    vector_memory_enabled: boolean;
    tool_output_retention_days?: number;
  };
  memory: {
    enabled: boolean;
    /** "local" embeds Qdrant under the app's data directory; no server needed. */
    backend: "local" | "server";
    url: string;
    collection_prefix: string;
    embedding_model: string;
    timeout_seconds: number;
    api_key_configured: boolean;
  };
  appearance: {
    theme: ThemeMode;
    theme_family: ThemeFamily;
    accent: ThemeAccent;
    reduced_motion: boolean;
    font_scale: number;
  };
  desktop: DesktopPreferences;
  chat: ChatPreferences;
  keyboard_shortcuts: Record<string, string>;
  updated_at: string;
}

export type ConversationEffort = "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";

/** What one conversation overrides; unset fields follow the defaults (4.6). */
export interface ConversationSettings {
  model?: string | null;
  effort?: ConversationEffort | null;
  system_prompt?: string | null;
  preset_id?: string | null;
}

export interface ConversationPreset extends ConversationSettings {
  id: string;
  name: string;
  preset_id?: null;
}

export interface ChatPreferences {
  custom_instructions: string;
  presets: ConversationPreset[];
  auto_titles: boolean;
}

export interface ProjectSummary {
  id: string;
  name: string;
  instructions: string;
  created_at: number;
  updated_at: number;
  session_count: number;
}

export interface SearchSnippet {
  text: string;
  match: boolean;
}

export interface SearchResult {
  session_id: string;
  title: string;
  mode: string;
  updated_at: number;
  pinned: boolean;
  message_seq: number | null;
  snippet: SearchSnippet[];
}

export interface DesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
  /** A system notification when a long run ends while Flow is in the background. */
  notify_when_done: boolean;
}

export interface SessionSummary {
  id: string;
  mode: "coding" | "research" | "chat" | "skeleton";
  title: string;
  created_at: number;
  updated_at: number;
  message_count: number;
  provider_profile_id: string | null;
  workspace_profile_id: string | null;
  provider?: Partial<ProviderProfile> | null;
  workspace?: WorkspaceProfile | null;
  permission?: {
    mode?: PermissionMode;
    capabilities?: Partial<PermissionMap>;
    tool_permissions?: ToolPermissionMap;
    session_tools?: ToolPermissionMap;
  } | null;
  context_summary?: string | null;
  requires_rebind: boolean;
  pinned?: boolean;
  project_id?: string | null;
  settings?: ConversationSettings | null;
}

export interface RunRecord {
  id: string;
  session_id: string;
  turn_id: string;
  status:
    | "queued"
    | "running"
    | "planning"
    | "executing"
    | "verifying"
    | "awaiting_approval"
    | "completed"
    | "failed"
    | "cancelled";
  started_at: number;
  completed_at: number | null;
  outcome: string | null;
  error_code: string | null;
  usage: Record<string, number | string | boolean | null> | null;
  snapshot: Record<string, unknown> | null;
}

export interface Bootstrap {
  api_version: "v1";
  auth_required: boolean;
  onboarding_required: boolean;
  settings: AppSettings;
  providers: ProviderProfile[];
  search_profiles: SearchProfile[];
  workspaces: WorkspaceProfile[];
  sessions: SessionSummary[];
  features: Record<string, boolean>;
  security: {
    credential_store: "windows_credential_manager" | "os_keyring" | "process_memory";
    credential_store_durable: boolean;
    authenticated_transport: boolean;
  };
  memory: MemoryHealth;
}

export interface MemoryHealth {
  enabled: boolean;
  /**
   * Which store answered. Mirrors the `name` property of each vector store in
   * `backend/app/memory/vector.py`, and is pinned there by
   * `test_memory_health_adapter_names.py` — the embedded backend reports
   * `qdrant-local`, which this union used to omit entirely.
   */
  adapter: "disabled" | "qdrant" | "qdrant-local" | "qdrant-degraded";
  healthy: boolean;
  error?: string;
  url?: string;
  collection?: string;
  embedding_model?: string;
}

export interface ProviderRuntimeStatus {
  provider_id: string;
  mode: "managed" | "external";
  state: "stopped" | "starting" | "running" | "stopping" | "failed" | "external";
  base_url: string | null;
  pid: number | null;
  started_at: string | null;
  last_error: string | null;
}

export interface ModelInfo {
  id: string;
  name: string;
  context_window: number | null;
  max_output_tokens?: number | null;
  capabilities: ProviderCapabilities;
  size: number | null;
  modified_at: string | null;
  details: Record<string, unknown>;
  pricing?: Record<string, string>;
}

export interface ProviderCatalogPreset {
  id: string;
  label: string;
  kind: ProviderKind;
  base_url: string;
  model: string;
  description: string;
  recommended: boolean;
  requires_api_key: boolean;
  local: boolean;
}

export interface ProviderTestResult {
  ok: boolean;
  provider_id: string;
  checked_at: string;
  message: string;
  /** ProviderError.code on failure, so the UI can offer the right next step. */
  code?: string | null;
  models: ModelInfo[];
  /** True only when a real streamed completion ran, not merely discovery. */
  inference_verified?: boolean;
}

export type OperationStatus =
  "queued" | "running" | "succeeded" | "failed" | "cancelled" | "interrupted";

export interface OperationRecord {
  id: string;
  kind: "ollama_pull" | "graph_build";
  provider_id: string;
  target: string;
  status: OperationStatus;
  progress: number | null;
  completed: number | null;
  total: number | null;
  message: string;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ArtifactRecord {
  id: string;
  session_id: string;
  run_id: string | null;
  kind: string;
  title: string;
  content: string;
  metadata: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface ResearchSource {
  id: string;
  session_id: string;
  run_id: string | null;
  url: string;
  title: string;
  status: string;
  metadata: Record<string, unknown>;
  content_hash: string | null;
  retrieved_at: number | null;
  error: string | null;
  publisher?: string | null;
  author?: string | null;
  published_at?: string | null;
}

export interface ResearchDocument {
  id: string;
  source_id: string;
  media_type: string;
  content: string;
  content_hash: string;
  created_at: number;
}

export interface ResearchNote {
  id: string;
  session_id: string;
  run_id: string | null;
  source_id: string;
  question: string;
  excerpt: string;
  note: string;
  created_at: number;
  updated_at: number;
  claim?: string | null;
  /** Where in the source: a heading, page or section. */
  locator?: string | null;
}

export interface ReportCitation {
  id: string;
  artifact_id: string;
  source_id: string;
  note_id: string | null;
  citation_number: number;
  locator: string | null;
  claim_text: string;
}

/** A node as the code graph services report it; extras depend on the query. */
export interface GraphNodeRef {
  id: string;
  kind: string | null;
  label: string | null;
  qualname: string | null;
  path: string | null;
  line: number | null;
  score?: number | null;
  signature?: string | null;
  doc?: string | null;
  /** The relationship that led here (`calls`, `imports`...). */
  edge?: string | null;
  /** An import relationship: the names it brings in. */
  names?: string[] | null;
  distance?: number | null;
  degree?: number | null;
  rank?: number | null;
}

export interface GraphHop extends GraphNodeRef {
  via: { kind: string | null; direction: "forward" | "backward" } | null;
}

export type CodeGraphState = "idle" | "building" | "ready" | "error";

export interface CodeGraphStatus {
  state: CodeGraphState;
  progress: { phase: string | null; done: number; total: number };
  error: string | null;
  files?: number | null;
  symbols?: number | null;
  packages?: number | null;
  edges?: number | null;
  loc?: number | null;
  version?: number | null;
  /** Seconds since the epoch. */
  built_at?: number | null;
}

/** One symbol of a file's outline, with the symbols it contains. */
export interface CodeGraphOutlineItem {
  id: string;
  label: string | null;
  kind: string | null;
  line: number | null;
  end_line: number | null;
  signature: string | null;
  children: CodeGraphOutlineItem[];
}

export interface CodeGraphMetrics {
  loc: number;
  /** Commits that touched the file in the last 1,000 (0 without git). */
  churn: number;
  fan_in: number;
  fan_out: number;
}

export interface CodeGraphDetails extends GraphNodeRef {
  attributes: Record<string, unknown>;
  callers: GraphNodeRef[];
  callees: GraphNodeRef[];
  imports: GraphNodeRef[];
  /** Files that import this file, or (for a symbol) import it by name. */
  imported_by: GraphNodeRef[];
  extends: GraphNodeRef[];
  subclasses: GraphNodeRef[];
  tested_by: GraphNodeRef[];
  contains: GraphNodeRef[];
  outline: CodeGraphOutlineItem[];
  metrics: CodeGraphMetrics | null;
}

/** One file importing another (or a package), with what it brings in. */
export interface CodeGraphImportLink {
  source: string;
  target: string;
  kind: string;
  names: string[];
  lines: number[];
}

/** One call or inheritance between two pieces of code. */
export interface CodeGraphEdgePair {
  source: GraphNodeRef;
  target: GraphNodeRef;
  kind: string;
  lines: number[];
}

export interface CodeGraphOccurrence {
  path: string;
  line: number;
  kind: string;
  /** The source line, when it could be read. */
  text: string | null;
}

/** Why one drawn node connects to another. */
export interface CodeGraphEdgeDetails {
  source: GraphNodeRef;
  target: GraphNodeRef;
  kinds: string[];
  names: string[];
  imports: CodeGraphImportLink[];
  pairs: CodeGraphEdgePair[];
  occurrences: CodeGraphOccurrence[];
  /** Folders and areas: the file pairs that make up the connection. */
  files: { source: string; target: string; weight: number }[];
  /** Relationships found, before the lists were cut short. */
  total: number;
}

export type CodeGraphLevel = "clusters" | "folders" | "files" | "symbols";
export type CodeGraphHidden = "tests" | "vendored" | "generated" | "external";

export interface CodeGraphViewNode {
  id: string;
  label: string | null;
  kind: string | null;
  path: string | null;
  line: number | null;
  language: string | null;
  directory: string | null;
  community: number | null;
  degree: number;
  rank: number;
  loc: number;
  /** Commits touching the node's file(s) in the last 1,000. */
  churn: number;
  test: boolean;
  /** Clusters and folders: how many files the node holds. */
  size?: number | null;
  /** Folders: drawn for context, outside the folder that was opened. */
  context?: boolean;
}

export interface CodeGraphViewEdge {
  source: string;
  target: string;
  kind: string | null;
  weight: number;
}

export interface CodeGraphView {
  level: CodeGraphLevel;
  nodes: CodeGraphViewNode[];
  edges: CodeGraphViewEdge[];
  /** The node cap cut the view short. */
  truncated: boolean;
}

export interface CodeGraphImpact {
  count: number;
  files: string[];
  file_count: number;
  tests: string[];
  nodes: GraphNodeRef[];
  /** An impact of several files: those of them in the graph. */
  changed: string[];
}

export interface CodeGraphHotspot {
  path: string;
  churn: number;
  loc: number;
  score: number;
}

export interface CodeGraphCommunity {
  id: string;
  name: string;
  size: number;
  sample: string[];
}

export interface CodeGraphInsights {
  entry_points: string[];
  hubs: GraphNodeRef[];
  cycles: string[][];
  orphans: GraphNodeRef[];
  communities: CodeGraphCommunity[];
  /** Files that change most and are largest (empty without git history). */
  hotspots: CodeGraphHotspot[];
}

export interface CodeGraphOverview {
  languages: Record<string, number>;
  external_packages: string[];
  areas: CodeGraphCommunity[];
  entry_points: string[];
  hubs: (string | null)[];
  cycles: number;
}

export interface CodeGraphModule {
  path: string;
  language: string | null;
  loc: number | null;
  churn: number | null;
  symbols: GraphNodeRef[];
  imports: string[];
  imported_by: (string | null)[];
  tested_by: (string | null)[];
}

export interface CodeGraphExport {
  format: string;
  nodes: ({ id: string } & Record<string, unknown>)[];
  edges: { source: string; target: string; kind: string | null }[];
}
