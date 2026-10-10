"""Validated environment configuration; desktop profiles remain in Settings."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_REPO_ROOT / ".env")
_PREFIXED_FIELDS = {
    "auth_token",
    "allowed_origins",
    "allow_no_auth",
    "enable_demos",
    "enable_mock_search",
    "desktop_log_path",
}


#: Prefix of the same variables before the product was renamed to Flow.
LEGACY_PREFIX = "OPEN_FRIDAY_"


def _environment_name(field: str) -> str:
    return ("FLOW_" if field in _PREFIXED_FIELDS else "") + field.upper()


def _http_url(value: str, *, origin: bool = False) -> str:
    try:
        parsed = urlsplit(value)
        port = parsed.port
        valid = (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
            and not parsed.query
            and (port is None or port > 0)
            and not any(char.isspace() or ord(char) < 32 for char in value)
            and (not origin or parsed.path in {"", "/"})
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            "use an HTTP(S) origin"
            if origin
            else "use an HTTP(S) URL without credentials, query or fragment"
        )
    return value.rstrip("/") if origin else value


class Config(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        populate_by_name=True,
        alias_generator=_environment_name,
        hide_input_in_errors=True,
        validate_default=True,
        allow_inf_nan=False,
    )
    tavily_api_key: str | None = Field(default=None, repr=False)
    workspace_dir: Path = _REPO_ROOT / "workspace"
    data_dir: Path = _REPO_ROOT / "data"
    log_level: Literal["debug", "info", "warning", "error", "critical"] = "info"
    desktop_log_path: Path | None = None
    llm_provider: (
        Literal["ollama", "openrouter", "vllm", "anthropic", "openai_compatible"] | None
    ) = None
    openai_api_key: str | None = Field(default=None, repr=False)
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = ""
    anthropic_api_key: str | None = Field(default=None, repr=False)
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""
    openrouter_api_key: str | None = Field(default=None, repr=False)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openrouter/free"
    vllm_api_key: str | None = Field(default=None, repr=False)
    vllm_base_url: str = "http://127.0.0.1:8000/v1"
    vllm_model: str = ""
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    frontend_dir: Path | None = None
    sandbox: Literal["auto", "local", "docker"] = "auto"
    allow_host_execution: bool = False
    searxng_url: str | None = None
    fastembed_cache_path: Path | None = None
    auth_token: str | None = Field(default=None, repr=False)
    allowed_origins: frozenset[str] = frozenset()
    allow_no_auth: bool = False
    enable_demos: bool = False
    enable_mock_search: bool = False
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: str | None = Field(default=None, repr=False)
    qdrant_collection_prefix: str = "flow_live_test"
    qdrant_embedding_model: str = "BAAI/bge-small-en-v1.5"
    codechat_run_live_openrouter: bool = False
    codechat_run_live_ollama: bool = False
    codechat_run_live_vllm: bool = False
    codechat_run_live_tavily: bool = False
    codechat_run_live_qdrant: bool = False
    codechat_run_live_fastembed: bool = False

    @field_validator("llm_provider", "sandbox", "log_level", mode="before")
    @classmethod
    def normalize_selection(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("desktop_log_path")
    @classmethod
    def validate_desktop_log_path(
        cls, value: Path | None, info: ValidationInfo
    ) -> Path | None:
        if value is None:
            return None
        data_dir = info.data.get("data_dir")
        if (
            not isinstance(data_dir, Path)
            or value.name != "desktop.log"
            or value.resolve().parent != data_dir.resolve().parent
        ):
            raise ValueError(
                "use only desktop.log beside the application data directory"
            )
        return value

    @field_validator(
        "allow_host_execution",
        "enable_demos",
        "enable_mock_search",
        mode="before",
    )
    @classmethod
    def validate_boolean(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized not in {"0", "1", "true", "false", "yes", "no", "on", "off"}:
                raise ValueError("use 0/1, true/false, yes/no or on/off")
            return normalized in {"1", "true", "yes", "on"}
        return value

    @field_validator(
        "allow_no_auth",
        "codechat_run_live_openrouter",
        "codechat_run_live_ollama",
        "codechat_run_live_vllm",
        "codechat_run_live_tavily",
        "codechat_run_live_qdrant",
        "codechat_run_live_fastembed",
        mode="before",
    )
    @classmethod
    def validate_auth_flag(cls, value: object) -> object:
        # Preserve the existing security boundary: only literal 1 opts out.
        if isinstance(value, str):
            if value not in {"0", "1"}:
                raise ValueError(
                    "use 0 or 1; set 1 only to explicitly enable the feature"
                )
            return value == "1"
        return value

    @field_validator("auth_token")
    @classmethod
    def validate_token(cls, value: str | None) -> str | None:
        if value and any(
            char.isspace() or not 33 <= ord(char) <= 126 for char in value
        ):
            raise ValueError("use a printable ASCII token without whitespace")
        return value

    @field_validator(
        "ollama_base_url",
        "anthropic_base_url",
        "openai_base_url",
        "openrouter_base_url",
        "vllm_base_url",
        "searxng_url",
        "qdrant_url",
    )
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        return _http_url(value) if value is not None else None

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        return (
            frozenset(item.strip() for item in value.split(",") if item.strip())
            if isinstance(value, str)
            else value
        )

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, value: frozenset[str]) -> frozenset[str]:
        return frozenset(_http_url(item, origin=True) for item in value)

    @field_validator(
        "workspace_dir",
        "data_dir",
        "frontend_dir",
        "fastembed_cache_path",
        mode="before",
    )
    @classmethod
    def validate_path(cls, value: object) -> object:
        if isinstance(value, (str, Path)) and any(
            ord(char) < 32 for char in str(value)
        ):
            raise ValueError("use a filesystem path without control characters")
        return value

    @field_validator(
        "workspace_dir", "data_dir", "frontend_dir", "fastembed_cache_path"
    )
    @classmethod
    def validate_directory(cls, value: Path | None) -> Path | None:
        if value is not None and value.exists() and not value.is_dir():
            raise ValueError("set a directory path, not an existing file")
        return value

    @field_validator("frontend_dir")
    @classmethod
    def validate_frontend(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "index.html").is_file():
            raise ValueError("set a built frontend directory containing index.html")
        return value

    @field_validator("qdrant_collection_prefix")
    @classmethod
    def validate_collection(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
            raise ValueError("use 1-128 letters, digits, underscores or hyphens")
        return value

    @field_validator("qdrant_embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError(
                "set a nonempty embedding model ID without control characters"
            )
        return value

    @property
    def has_tavily_key(self) -> bool:
        return self.tavily_api_key is not None

    @property
    def has_openrouter_key(self) -> bool:
        return self.openrouter_api_key is not None

    @property
    def db_path(self) -> Path:
        # Storage anchor: preserve existing databases and user data.
        return self.data_dir / "code_chat.db"

    @property
    def audit_path(self) -> Path:
        return self.data_dir / "audit.log"

    @property
    def settings_db_path(self) -> Path:
        return self.data_dir / "settings.db"


ENVIRONMENT_VARIABLES = frozenset(
    _environment_name(name) for name in Config.model_fields
)


def load_config(environment: Mapping[str, str] | None = None) -> Config:
    """Validate known variables; empty values retain documented defaults."""
    source = os.environ if environment is None else environment
    values: dict[str, str] = {}
    for name in ENVIRONMENT_VARIABLES:
        raw = source.get(name, "").strip()
        if not raw and name.startswith("FLOW_"):
            # Set before the product was renamed; still honoured.
            raw = source.get(LEGACY_PREFIX + name[len("FLOW_") :], "").strip()
        if raw:
            values[name] = raw
    try:
        cfg = Config.model_validate(values)
    except ValidationError as error:
        problems = []
        for detail in error.errors(include_input=False, include_url=False):
            variable = str(detail["loc"][0])
            variable = (
                _environment_name(variable)
                if variable in Config.model_fields
                else variable
            )
            problems.append(
                f"{variable}: {detail['msg']}; "
                "set a valid value or leave it empty to use the default"
            )
        raise ValueError("Invalid configuration: " + "; ".join(problems)) from None

    # Programmatic partial Config objects remain useful for adapter unit tests.
    # Environment startup requires every input for an explicitly selected client.
    required: list[tuple[str, str | None]] = []
    if cfg.llm_provider == "ollama":
        required.append(("OLLAMA_MODEL", cfg.ollama_model))
    elif cfg.llm_provider == "vllm":
        required.append(("VLLM_MODEL", cfg.vllm_model))
    elif cfg.llm_provider == "openai_compatible":
        required.append(("OPENAI_MODEL", cfg.openai_model))
    elif cfg.llm_provider == "anthropic":
        required.extend(
            [
                ("ANTHROPIC_API_KEY", cfg.anthropic_api_key),
                ("ANTHROPIC_MODEL", cfg.anthropic_model),
            ]
        )
    elif cfg.llm_provider == "openrouter":
        required.extend(
            [
                ("OPENROUTER_API_KEY", cfg.openrouter_api_key),
                ("OPENROUTER_MODEL", cfg.openrouter_model),
            ]
        )
    for variable, value in required:
        if not value:
            raise ValueError(
                f"Invalid configuration: {variable}: "
                "set a value for the selected LLM_PROVIDER"
            )
    from .audit import register_secret

    for secret in (
        cfg.tavily_api_key,
        cfg.openrouter_api_key,
        cfg.anthropic_api_key,
        cfg.openai_api_key,
        cfg.vllm_api_key,
        cfg.qdrant_api_key,
        cfg.auth_token,
    ):
        register_secret(secret)
    return cfg


config = load_config()
