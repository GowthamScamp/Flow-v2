export type ProviderKind = "ollama" | "openrouter" | "vllm";
export type SearchProfileKind = "tavily" | "searxng" | "perplexica" | "duckduckgo";
export type SearchOptimizationMode = "speed" | "balanced" | "quality";
export type SearchProfileHealth = "unknown" | "healthy" | "unhealthy";
export type PermissionMode = "supervised" | "strict" | "full";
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
export type ResearchBasis =
  | "model_knowledge"
  | "externally_verified"
  | "mixed"
  | "verification_unavailable";
export type ThemeMode = "light" | "dark" | "system";
/** Palette family. Orthogonal to light/dark and to the accent. */
export type ThemeFamily = "friday" | "aurora" | "forest" | "sand" | "mono";
/** Interactive hue. "default" defers to whatever the family sets. */
export type ThemeAccent = "default" | "blue" | "violet" | "teal" | "amber" | "rose";

export interface ProviderProfile {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  model: string;
  context_window: number;
  max_output_tokens: number;
  temperature: number;
  capabilities: {
    tool_calling: boolean | null;
    vision: boolean | null;
    json_mode: boolean | null;
    raw: string[];
  };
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
  enabled?: boolean;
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
  permissions: { defaults: PermissionMap };
  agent: {
    max_turns: number;
    context_window: number;
    max_output_tokens: number;
    retry_count: number;
  };
  research: {
    selected_search_profile_id: string | null;
    search_backend: "disabled" | "tavily" | "searxng" | "perplexica" | "duckduckgo";
    searxng_base_url: string | null;
    max_sources: number;
    fetch_timeout_seconds: number;
    fallback_enabled: boolean;
    fallback_cooldown_seconds: number;
  };
  code_graph: {
    enabled: boolean;
    binary_path: string | null;
    auto_build: boolean;
    auto_update: boolean;
    update_debounce_seconds: number;
    build_timeout_seconds: number;
  };
  privacy: {
    retain_history: boolean;
    history_retention_days: number;
    audit_enabled: boolean;
    audit_retention_days: number;
    vector_memory_enabled: boolean;
  };
  memory: {
    enabled: boolean;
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
  keyboard_shortcuts: Record<string, string>;
  updated_at: string;
}

export interface DesktopPreferences {
  launch_on_startup: boolean;
  restore_window: boolean;
  open_logs_on_error: boolean;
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
    mode?: "strict" | "supervised" | "full";
    capabilities?: Partial<PermissionMap>;
  } | null;
  context_summary?: string | null;
  requires_rebind: boolean;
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
  usage: Record<string, number> | null;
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
  adapter: "disabled" | "qdrant";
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
  capabilities: {
    tool_calling: boolean | null;
    vision: boolean | null;
    json_mode: boolean | null;
    raw: string[];
  };
  size: number | null;
  modified_at: string | null;
  details: Record<string, unknown>;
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
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "interrupted";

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

export interface GraphStatus {
  available: boolean;
  binary: string | null;
  enabled: boolean;
  built: boolean;
  building: boolean;
  node_count: number | null;
  edge_count: number | null;
  built_at: string | null;
  graph_bytes: number | null;
  last_error: string | null;
}

export interface GraphQueryInput {
  action: "query" | "path" | "explain" | "affected";
  query?: string;
  source?: string;
  target?: string;
  depth?: number;
}

export interface GraphBuildResponse {
  operation: OperationRecord;
  status: GraphStatus;
}
