/** The two model providers (ADR-035). */
export type ProviderKind = "ollama" | "openrouter";
export type SearchProfileKind = "tavily" | "searxng" | "duckduckgo" | "exa" | "brave";
export type SearchProfileHealth = "unknown" | "healthy" | "unhealthy";
export type PermissionMode = "ask_only" | "supervised" | "strict" | "auto_edit" | "full";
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
  | "local_models"
  | "computer_use";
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
export type UsageMode = "chat" | "coding" | "research";
export type UsagePeriod = "7d" | "30d" | "all";
export interface ModeUsage {
  mode: UsageMode;
  calls: number;
  /** Prompt plus completion tokens, estimated where the provider gave none. */
  tokens: number;
  /** This mode's share of its breakdown's tokens; the shares sum to 100. */
  percent: number;
}
export interface UsageBreakdown {
  calls: number;
  tokens: number;
  estimated_tokens: number;
  cost_usd: string;
  unknown_cost_calls: number;
  modes: ModeUsage[];
}
/** One delivered research run (ADR-040), kept on this computer. */
export interface ResearchRunUsage {
  run_id: string;
  session_id: string;
  mode: string;
  format: string;
  took_s: number;
  budget_s: number;
  /** Tavily credits spent by its searches and extracts. */
  credits: number;
  searches: number;
  extracts: number;
  sources: number;
  grounded: boolean;
  /** Stages whose time ran out, so their fallback supplied the result. */
  deadlines: string[];
  finished_at: number;
}
export interface ResearchModeUsage {
  mode: string;
  runs: number;
  credits: number;
  searches: number;
  extracts: number;
  average_s: number;
  over_time: number;
}
/** Settings → Usage: the latest research runs and their totals by mode. */
export interface ResearchUsage {
  runs: ResearchRunUsage[];
  modes: ResearchModeUsage[];
}
/** Settings → Usage: Ollama and the API as two breakdowns, never one total. */
export interface UsageSummary {
  period: UsagePeriod;
  since: number | null;
  local: UsageBreakdown;
  api: UsageBreakdown;
  unattributed_calls: number;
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
  workspace_commands?: Record<string, string[]>;
}
export type ResearchBasis =
  "model_knowledge" | "externally_verified" | "mixed" | "verification_unavailable";
export type ThemeMode = "light" | "dark" | "system";
/** Palette family. Orthogonal to light/dark and to the accent. */
export type ThemeFamily = "flow" | "classic" | "aurora" | "forest" | "sand" | "mono";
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
  enabled: boolean;
  last_health: "unknown" | "healthy" | "unhealthy";
  last_error: string | null;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
  api_key_configured: boolean;
  api_key_masked: string | null;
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
  enabled?: boolean;
}

export interface SearchProfileUpdateInput {
  name?: string;
  base_url?: string;
  api_key?: string;
  clear_api_key?: boolean;
  max_results?: number;
  timeout_seconds?: number;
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
    search_backend: "disabled" | "tavily" | "searxng" | "duckduckgo" | "exa" | "brave";
    searxng_base_url: string | null;
    max_sources: number;
    fetch_timeout_seconds: number;
    fallback_enabled: boolean;
    fallback_cooldown_seconds: number;
    /** Standard does moderate research, Deep goes deep (ADR-058). */
    default_preset: "standard" | "deep";
    /** The format when a client chooses none (API v1; the app sends its own). */
    default_format: "chat" | "detailed";
    /** US$ one research run may spend on an API model. */
    max_cost_usd: number;
    /** Retired with plan review and clarifying questions; kept so saved
     * settings round-trip. */
    review_plan: boolean;
    clarify: boolean;
    worker_provider_id: string | null;
    /** Web search in every mode, chosen in the chat box (ADR-057). */
    web_search: "off" | "ask" | "auto";
  };
  /** How Flow runs a model on this computer with Ollama (ADR-036). */
  local_models: LocalModelSettings;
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
  apps: AppsSettings;
  chat: ChatPreferences;
  keyboard_shortcuts: Record<string, string>;
  updated_at: string;
}

export type ConversationEffort = "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";

/** What one conversation overrides; unset fields follow the defaults (4.6). */
export interface ConversationSettings {
  model?: string | null;
  effort?: ConversationEffort | null;
  /** The composer's Think toggle for a local model; null follows the default. */
  thinking?: boolean | null;
  system_prompt?: string | null;
  preset_id?: string | null;
}

export interface LocalModelSettings {
  /** Start `ollama serve` when nothing answers at the profile's address. */
  start_ollama: boolean;
  /** Let an Ollama that Flow starts use an integrated GPU. */
  use_integrated_gpu: boolean;
  /** Load the selected Ollama model as Flow starts. */
  load_on_start: boolean;
  /** The most context a model on this computer is given. */
  context_window: number;
  /** How long a loaded model stays in memory. */
  keep_loaded: "until_close" | "until_unloaded" | "30m" | "5m";
  /** Read an open conversation into the model's cache before the next message. */
  prepare_conversations: boolean;
  /** Let models that can think do so in conversations with no preference. */
  think_by_default: boolean;
}

export type ModelRuntimeState = "offline" | "starting" | "loading" | "ready" | "unloaded" | "error";

/** Where the selected model is: running, loading, in memory, or not. */
export interface ModelRuntimeStatus {
  provider_id: string;
  kind: ProviderKind;
  model: string;
  state: ModelRuntimeState;
  /** Flow started this Ollama server and stops it when Flow exits. */
  managed: boolean;
  message?: string | null;
  size_bytes?: number | null;
  vram_bytes?: number | null;
  context_length?: number | null;
  expires_at?: string | null;
  /** The user unloaded it; only a message or Load brings it back. */
  unloaded_by_user: boolean;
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

/**
 * The mode a project was made in, as the server stores it; its conversations
 * may be of any mode. 2.x names: `chat` and `research` are both Work now.
 */
export type ProjectMode = "chat" | "research" | "coding";

/** The mode a new project is made in. The server stores `work` as `chat`. */
export type ProjectOrigin = "work" | "coding";

export interface ProjectSummary {
  id: string;
  name: string;
  instructions: string;
  created_at: number;
  updated_at: number;
  session_count: number;
  origin_mode: ProjectMode;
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
  /** The project the conversation is in, if any. */
  project_id?: string | null;
  snippet: SearchSnippet[];
}

export interface DesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
  /** A system notification when a long run ends while Flow is in the background. */
  notify_when_done: boolean;
  /** The global stop key, as an Electron accelerator ("Control+Alt+Shift+S"). */
  stop_key: string;
}

/** Work's apps (3.0): computer use, Flow's browser, and MCP connections. */
export interface AppsSettings {
  /** Look at and act in the user's apps (Windows). Off until turned on. */
  computer_use: boolean;
  /** Screenshots may go to a cloud model: a one-time consent. */
  cloud_screenshots: boolean;
  /** Flow's own browser, with a profile of its own. */
  browser: boolean;
  /** MCP connections; off stops every server at once. */
  mcp: boolean;
}

/** A grant the user chose to keep ("Always"), for an app or a folder. */
export interface AccessGrant {
  id: string;
  kind: "folder" | "app";
  target: string;
  level: "read" | "edit" | "edit_commands" | "look" | "act";
  scope: "always";
  display_name: string;
  created_at?: string;
}

/** One rule of the built-in list of apps Flow refuses, or asks before using. */
export interface BlockRule {
  kind: string;
  level: "refuse" | "ask";
  reason: string;
  names: string[];
  packages: string[];
}

export interface Blocklist {
  rules: BlockRule[];
  always_refused: string[];
}

/** The installed skills, and the folders that could not be used as one. */
export interface SkillList {
  /** Where skills are installed; it need not exist yet. */
  folder: string;
  skills: { name: string; description: string }[];
  problems: { name: string; message: string }[];
}

export type McpPermission = "always" | "ask" | "block";

/** A kept (approved) tool of an MCP server. */
export interface McpTool {
  name: string;
  title: string;
  description: string;
  input_schema: Record<string, unknown>;
  read_only: boolean;
  destructive: boolean;
  idempotent: boolean;
  open_world: boolean;
  pin: string;
  permission: McpPermission;
  /** It sends or changes something outside Flow. */
  acts_outward: boolean;
  decision: "allow" | "ask" | "deny";
  decision_reason: string;
}

export interface McpServer {
  id: string;
  name: string;
  transport: "stdio" | "http" | "builtin";
  command: string;
  args: string[];
  env: Record<string, string>;
  secret_env_names: string[];
  cwd: string | null;
  url: string;
  client_id: string | null;
  enabled: boolean;
  sending: boolean;
  tools: McpTool[];
  /** Exactly what Flow will run, for the user to read before a check. */
  command_line: string;
  review_needed: boolean;
  checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface McpServerCreateInput {
  name: string;
  transport: "stdio" | "http";
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  secret_env?: Record<string, string>;
  url?: string;
  client_id?: string | null;
}

export interface McpServerUpdateInput {
  name?: string | null;
  enabled?: boolean | null;
  sending?: boolean | null;
  permissions?: Record<string, McpPermission> | null;
}

/** A tool a check found, beside what was kept before. */
export interface McpDiscoveredTool {
  name: string;
  title: string;
  description: string;
  input_schema: Record<string, unknown>;
  read_only: boolean;
  destructive: boolean;
  idempotent: boolean;
  open_world: boolean;
  pin: string;
  acts_outward: boolean;
  default_permission: McpPermission;
  permission: McpPermission;
  change: "new" | "changed" | "unchanged";
  previous_description?: string | null;
  previous_title?: string | null;
}

export interface McpRemovedTool {
  name: string;
  title: string;
  description: string;
}

export interface McpDiscovery {
  ok: boolean;
  message: string;
  sign_in_required: boolean;
  server_name: string;
  tools?: McpDiscoveredTool[];
  removed?: McpRemovedTool[];
  changed: boolean;
  pins?: Record<string, string>;
}

export interface McpReviewInput {
  /** Exactly the pins the check returned, so nothing changed is approved unseen. */
  pins: Record<string, string>;
  permissions?: Record<string, McpPermission>;
}

export interface McpSignIn {
  ok: boolean;
  message: string;
}

/** A built-in connector's sign-in: needs an app id, signed out, or signed in. */
export type ConnectorState = "needs_setup" | "signed_out" | "signed_in";

/** A connector built into Flow (Outlook, Teams), run as an in-process MCP server. */
export interface Connector {
  id: string;
  name: string;
  description: string;
  provider: string;
  state: ConnectorState;
  message: string;
  /** The app (client) id the provider's sign-in uses; null when none is set. */
  client_id: string | null;
  /** The environment variable that can supply the app id instead. */
  client_id_env: string;
  enabled: boolean;
  sending: boolean;
  tools: McpTool[];
}

export interface ConnectorUpdateInput {
  enabled?: boolean | null;
  sending?: boolean | null;
  /** An empty string clears the app id. */
  client_id?: string | null;
}

export interface ConnectorSignIn {
  ok: boolean;
  message: string;
  connector: Connector;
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
