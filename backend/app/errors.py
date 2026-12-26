"""Public error-code catalog shared by REST, WebSocket and OpenAPI."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field

from .audit import redact_sensitive


class ErrorCode(StrEnum):
    APPROVAL_EDIT_TOO_LARGE = "approval_edit_too_large"
    ARTIFACT_NOT_FOUND = "artifact_not_found"
    ARTIFACT_READ_ONLY = "artifact_read_only"
    ARTIFACT_PERSISTENCE_FAILED = "artifact_persistence_failed"
    AUTHENTICATION_REQUIRED = "authentication_required"
    CHECKPOINT_CONFLICT = "checkpoint_conflict"
    CHECKPOINT_INVALID = "checkpoint_invalid"
    CHECKPOINT_NOT_FOUND = "checkpoint_not_found"
    CHECKPOINT_REVERT_FAILED = "checkpoint_revert_failed"
    CHECKPOINT_WORKSPACE_MISMATCH = "checkpoint_workspace_mismatch"
    CITATION_VALIDATION_FAILED = "citation_validation_failed"
    CONFLICT = "conflict"
    DESKTOP_CONTROL_UNAVAILABLE = "desktop_control_unavailable"
    DOCUMENT_INDEX_FAILED = "document_index_failed"
    DOCUMENT_NOT_FOUND = "document_not_found"
    DOCUMENT_UNREADABLE = "document_unreadable"
    EMPTY_PROMPT = "empty_prompt"
    EMPTY_RESPONSE = "empty_response"
    ENTRY_EXISTS = "entry_exists"
    ENTRY_NOT_FOUND = "entry_not_found"
    ENTRY_UNAVAILABLE = "entry_unavailable"
    FILE_CHANGED = "file_changed"
    FILE_NOT_FOUND = "file_not_found"
    FILE_NOT_UTF8 = "file_not_utf8"
    FILE_TOO_LARGE = "file_too_large"
    FILE_UNAVAILABLE = "file_unavailable"
    GRACEFUL_SHUTDOWN_UNAVAILABLE = "graceful_shutdown_unavailable"
    GRAPH_BUILDING = "graph_building"
    GRAPH_FAILED = "graph_failed"
    GRAPH_NODE_NOT_FOUND = "graph_node_not_found"
    INTERNAL_ERROR = "internal_error"
    INVALID_ARTIFACT_UPDATE = "invalid_artifact_update"
    INVALID_CONTENT_LENGTH = "invalid_content_length"
    INVALID_MESSAGE = "invalid_message"
    INVALID_RUN_STATUS = "invalid_run_status"
    LIBRARY_UNAVAILABLE = "library_unavailable"
    LOOPBACK_REQUIRED = "loopback_required"
    MEMORY_DEGRADED = "memory_degraded"
    MEMORY_UNAVAILABLE = "memory_unavailable"
    MODE_FIXED = "mode_fixed"
    MODEL_INSPECTION_UNSUPPORTED = "model_inspection_unsupported"
    MODEL_MISSING = "model_missing"
    MODEL_OUT_OF_MEMORY = "model_out_of_memory"
    NOT_FOUND = "not_found"
    OLLAMA_ERROR = "ollama_error"
    OLLAMA_UNAVAILABLE = "ollama_unavailable"
    PATH_IS_SYMLINK = "path_is_symlink"
    PATH_IS_WORKSPACE_ROOT = "path_is_workspace_root"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    PERSISTENCE_ERROR = "persistence_error"
    PRIVACY_CLEANUP_FAILED = "privacy_cleanup_failed"
    PRIVACY_SETTINGS_UNAVAILABLE = "privacy_settings_unavailable"
    PROMPT_TOO_LARGE = "prompt_too_large"
    PROVIDER_AUTHENTICATION_FAILED = "provider_authentication_failed"
    PROVIDER_CONFIGURATION_ERROR = "provider_configuration_error"
    PROVIDER_CONNECTION_ERROR = "provider_connection_error"
    PROVIDER_CONTEXT_LENGTH = "provider_context_length"
    PROVIDER_CANCELLED = "provider_cancelled"
    PROVIDER_DISABLED = "provider_disabled"
    PROVIDER_ENDPOINT_OR_MODEL_MISSING = "provider_endpoint_or_model_missing"
    PROVIDER_ERROR = "provider_error"
    PROVIDER_HTTP_ERROR = "provider_http_error"
    PROVIDER_INFERENCE_PROBE_FAILED = "provider_inference_probe_failed"
    PROVIDER_INFERENCE_PROBE_UNSUPPORTED = "provider_inference_probe_unsupported"
    PROVIDER_KIND_INVALID = "provider_kind_invalid"
    PROVIDER_KIND_UNSUPPORTED = "provider_kind_unsupported"
    PROVIDER_PAYMENT_REQUIRED = "provider_payment_required"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_REFUSED = "provider_refused"
    PROVIDER_OVERLOADED = "provider_overloaded"
    PROVIDER_SERVER_ERROR = "provider_server_error"
    PROVIDER_STREAM_INCOMPLETE = "provider_stream_incomplete"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_SECRET_MISSING = "provider_secret_missing"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    REPORT_FAILED = "report_failed"
    REPORT_NOT_FOUND = "report_not_found"
    REPORT_TOO_LARGE = "report_too_large"
    REQUEST_TOO_LARGE = "request_too_large"
    RESEARCH_NOT_RUNNING = "research_not_running"
    RESEARCH_PLAN_NOT_PENDING = "research_plan_not_pending"
    RESEARCH_RESUME_FAILED = "research_resume_failed"
    RUN_ERROR = "run_error"
    RUN_BUDGET_REACHED = "run_budget_reached"
    RUN_CANCELLED = "run_cancelled"
    RUN_FAILED = "run_failed"
    RUN_TOOLS_FAILED = "run_tools_failed"
    RUN_FINALIZATION_FAILED = "run_finalization_failed"
    RUN_NOT_FOUND = "run_not_found"
    RUN_STUCK = "run_stuck"
    TOOL_OUTPUT_NOT_FOUND = "tool_output_not_found"
    RUN_PERSISTENCE_UNAVAILABLE = "run_persistence_unavailable"
    SEARCH_DEGRADED = "search_degraded"
    SEARCH_PROVIDER_ERROR = "search_provider_error"
    SESSION_BUSY = "session_busy"
    SESSION_NOT_FOUND = "session_not_found"
    SESSION_REQUIRED = "session_required"
    SESSION_START_FAILED = "session_start_failed"
    SESSION_SYNC_FAILED = "session_sync_failed"
    SESSION_SYNC_PENDING = "session_sync_pending"
    SETTINGS_STORAGE_ERROR = "settings_storage_error"
    SOURCE_NOT_FOUND = "source_not_found"
    TERMINAL_NOT_ACTIVE = "terminal_not_active"
    VALIDATION_ERROR = "validation_error"
    WORKSPACE_BUSY = "workspace_busy"
    WORKSPACE_UNAVAILABLE = "workspace_unavailable"


class ErrorDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)
    code: ErrorCode
    message: str
    hint: str


_MESSAGES: dict[ErrorCode, tuple[str, str]] = {
    ErrorCode.INTERNAL_ERROR: (
        "An unexpected internal error occurred.",
        "Try again. If it repeats, collect diagnostics and include the request ID.",
    ),
    ErrorCode.PROVIDER_AUTHENTICATION_FAILED: (
        "The provider rejected its credentials.",
        "Update the API key in Settings and test the connection again.",
    ),
    ErrorCode.PROVIDER_RATE_LIMITED: (
        "The provider is temporarily rate limited.",
        "Wait before retrying, or select another provider or model in Settings.",
    ),
    ErrorCode.PROVIDER_PAYMENT_REQUIRED: (
        "The provider requires available credit.",
        "Check the provider account balance or choose another model.",
    ),
    ErrorCode.PROVIDER_REFUSED: (
        "The model declined this request.",
        "Rephrase the request, or choose another model.",
    ),
    ErrorCode.PROVIDER_CONNECTION_ERROR: (
        "Flow could not reach the model provider.",
        "Check your internet connection, or that Ollama is running, then send the "
        "message again.",
    ),
    ErrorCode.PROVIDER_TIMEOUT: (
        "The model provider did not answer in time.",
        "Send the message again. If it repeats, choose a smaller or faster model.",
    ),
    ErrorCode.PROVIDER_CONTEXT_LENGTH: (
        "This is longer than the model can read at once.",
        "Start a new task, attach less, or choose a model with a larger context "
        "window in Settings.",
    ),
    ErrorCode.PROVIDER_OVERLOADED: (
        "The model provider is overloaded.",
        "Wait a moment and send the message again, or choose another model.",
    ),
    ErrorCode.PROVIDER_SERVER_ERROR: (
        "The model provider had a problem of its own.",
        "Wait a moment and send the message again, or choose another model.",
    ),
    ErrorCode.PROVIDER_SECRET_MISSING: (
        "No API key is saved for this provider.",
        "Add the key in Settings, then test the connection.",
    ),
    ErrorCode.PROVIDER_DISABLED: (
        "This provider is turned off.",
        "Turn it on in Settings, or choose another provider.",
    ),
    ErrorCode.MODEL_MISSING: (
        "The selected model is not available.",
        "Choose an installed model in Settings, or download it there first.",
    ),
    ErrorCode.MODEL_OUT_OF_MEMORY: (
        "This computer does not have enough free memory for the model.",
        "Close other apps, lower the context size in Settings, or choose a smaller "
        "model.",
    ),
    ErrorCode.OLLAMA_UNAVAILABLE: (
        "Ollama is not running.",
        "Start Ollama, then try again. Flow can start an installed Ollama itself: "
        "see Settings.",
    ),
    ErrorCode.PROVIDER_ENDPOINT_OR_MODEL_MISSING: (
        "The provider endpoint or model was not found.",
        "Check the base URL and model ID in Settings, then test the connection.",
    ),
    ErrorCode.AUTHENTICATION_REQUIRED: (
        "Valid local authentication is required.",
        "Reconnect through the desktop app or use the configured local token.",
    ),
    ErrorCode.VALIDATION_ERROR: (
        "The request contains invalid values.",
        "Review the marked fields and try again.",
    ),
    ErrorCode.MODE_FIXED: (
        "Only a task in Work can turn Research on or off.",
        "Start a task in Work to research this.",
    ),
    ErrorCode.PERSISTENCE_ERROR: (
        "Your messages could not be saved.",
        "Check disk space and access to the application data directory.",
    ),
    ErrorCode.PATH_OUTSIDE_WORKSPACE: (
        "The requested path is outside the workspace.",
        "Select a path inside the configured workspace.",
    ),
    # The run's own limits and safeguards, not the provider (B-206): they used
    # to arrive as run_error, which reads as a provider failure.
    ErrorCode.RUN_BUDGET_REACHED: (
        "The run stopped at its step or context limit.",
        "Send another message to continue, narrow the task, or raise Maximum agent "
        "turns or Context window in Settings → Agent.",
    ),
    ErrorCode.RUN_STUCK: (
        "The run stopped because it was going round in circles.",
        "Tell it what it keeps missing or how to go on, or narrow the task. What it "
        "changed is still in place, and Undo restores the files.",
    ),
    ErrorCode.RUN_TOOLS_FAILED: (
        "The run stopped because every tool call failed for several rounds.",
        "Check the tool results above. A refused tool needs its permission in "
        "Settings → Permissions & sandbox; otherwise rephrase the request.",
    ),
    ErrorCode.EMPTY_RESPONSE: (
        "The model returned an empty answer.",
        "Try again, or turn Think off or raise Maximum output tokens in "
        "Settings → Agent.",
    ),
}


def _recovery_hint(code: ErrorCode) -> str:
    value = code.value
    if value == "workspace_busy":
        return "Wait for the work in this folder to finish, or stop it, then try again."
    if value == "session_busy":
        return "Wait for the active run to finish or stop it before continuing."
    if value.startswith(("provider_", "ollama_", "model_")):
        return "Check the provider and model in Settings, then test the connection."
    if "persistence" in value or value.startswith(("settings_", "privacy_")):
        return (
            "Check disk space and access to the application data directory, then retry."
        )
    if value.startswith("checkpoint_"):
        return "Review the checkpoint and workspace changes before retrying rollback."
    if value.startswith(("path_", "file_", "entry_", "workspace_")):
        return "Review the workspace, file path and access permissions, then retry."
    if value.startswith("graph_"):
        return "Wait for the code graph to finish building, or rebuild it."
    if value.startswith(("document_", "library_", "source_")):
        return "Check that the source is available and supported, then retry."
    if value.startswith("research_"):
        return "Check the research panel: start a run, approve its plan, or resume it."
    if value.startswith("search_"):
        return "Test the search profile in Settings or select another provider."
    if value.startswith("memory_"):
        return "Check the memory service in Settings; continue with local history."
    if value.endswith("_too_large"):
        return "Reduce the input size and try again."
    if value.endswith("_not_found") or code == ErrorCode.NOT_FOUND:
        return "Refresh the view and select an available item."
    return "Try again. Collect diagnostics and include the request ID if it repeats."


def _definition(code: ErrorCode) -> ErrorDefinition:
    message, hint = _MESSAGES.get(
        code,
        (
            code.value.replace("_", " ").capitalize() + ".",
            _recovery_hint(code),
        ),
    )
    return ErrorDefinition(code=code, message=message, hint=hint)


ERROR_DEFINITIONS: Mapping[ErrorCode, ErrorDefinition] = MappingProxyType(
    {code: _definition(code) for code in ErrorCode}
)


#: Codes the app raises that are not in the public catalog, and the public code
#: each is reported as. Without this they reached the user as internal_error,
#: with advice to collect diagnostics for a file of the wrong type.
_REPORTED_AS: Mapping[str, ErrorCode] = MappingProxyType(
    {
        "attachment_invalid": ErrorCode.DOCUMENT_UNREADABLE,
        "branch_invalid": ErrorCode.NOT_FOUND,
        "checkpoint_workspace_changed": ErrorCode.CHECKPOINT_CONFLICT,
        "import_invalid": ErrorCode.DOCUMENT_UNREADABLE,
        "message_not_found": ErrorCode.NOT_FOUND,
        "nothing_to_undo": ErrorCode.NOT_FOUND,
        "ollama_not_installed": ErrorCode.OLLAMA_UNAVAILABLE,
        "ollama_start_failed": ErrorCode.OLLAMA_UNAVAILABLE,
        "preview_failed": ErrorCode.CHECKPOINT_REVERT_FAILED,
        "rewind_failed": ErrorCode.CHECKPOINT_REVERT_FAILED,
        "rollback_failed": ErrorCode.CHECKPOINT_REVERT_FAILED,
        "undo_failed": ErrorCode.CHECKPOINT_REVERT_FAILED,
    }
)


def resolve_error_code(
    value: object, *, fallback: ErrorCode = ErrorCode.INTERNAL_ERROR
) -> ErrorCode:
    name = str(value)
    try:
        return ErrorCode(name)
    except ValueError:
        return _REPORTED_AS.get(name, fallback)


class ErrorResponse(BaseModel):
    code: ErrorCode
    message: str = Field(max_length=2_000)
    hint: str
    request_id: str
    # Legacy clients retain their structured detail fields during migration.
    detail: object | None = None


def error_fields(code: object, message: str | None = None) -> dict[str, object]:
    definition = ERROR_DEFINITIONS[resolve_error_code(code)]
    return {
        "code": definition.code.value,
        "message": str(redact_sensitive(message or definition.message))[:2_000],
        "hint": definition.hint,
    }
