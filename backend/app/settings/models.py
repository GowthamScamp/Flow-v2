"""Validated, API-safe settings models.

The persisted models in this module intentionally contain *references* to
credentials, never credential values.  API request models accept ``SecretStr``
values, while response models expose only a boolean and a fixed mask.
"""

from __future__ import annotations

import ipaddress
import os
import re
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import Enum, StrEnum
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from ..clock import utc_now
from ..llm.controls import ReasoningEffort, ReasoningOptions
from ..usage import PriceRates

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434"
OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
QDRANT_DEFAULT_URL = "http://127.0.0.1:6333"
TAVILY_DEFAULT_BASE_URL = "https://api.tavily.com"
SEARXNG_DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DUCKDUCKGO_DEFAULT_BASE_URL = "https://html.duckduckgo.com"

_PROFILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SECRET_REF = re.compile(r"^(?:keyring|memory|env):[A-Za-z0-9_.:-]{1,240}$")
_BLOCKED_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".home", ".lan")
_METADATA_HOSTS = {
    "instance-data.ec2.internal",
    "metadata.azure.internal",
    "metadata.google.internal",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, str_strip_whitespace=True
    )


class ProviderKind(StrEnum):
    __str__ = Enum.__str__
    OLLAMA = "ollama"
    OPENROUTER = "openrouter"
    # Retired kinds (ADR-035). Profiles of these kinds were archived by settings
    # migration v12; the values stay only so those rows and the provider
    # snapshots of old conversations still load. Nothing can create or run one.
    VLLM = "vllm"
    ANTHROPIC = "anthropic"
    OPENAI_COMPATIBLE = "openai_compatible"
    LOCAL_OPENAI_COMPATIBLE = "local_openai_compatible"


#: The two model providers Flow supports: a local Ollama, and OpenRouter.
ACTIVE_PROVIDER_KINDS = frozenset({ProviderKind.OLLAMA, ProviderKind.OPENROUTER})
ActiveProviderKind = Literal[ProviderKind.OLLAMA, ProviderKind.OPENROUTER]


class ProviderHealth(StrEnum):
    __str__ = Enum.__str__
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"


class SearchProfileKind(StrEnum):
    __str__ = Enum.__str__
    TAVILY = "tavily"
    SEARXNG = "searxng"
    DUCKDUCKGO = "duckduckgo"
    EXA = "exa"
    BRAVE = "brave"


#: Search kinds that authenticate with an API key. Each is pinned to its
#: official HTTPS host, so a stored key can only ever go there.
KEYED_SEARCH_KINDS = frozenset(
    {SearchProfileKind.TAVILY, SearchProfileKind.EXA, SearchProfileKind.BRAVE}
)
EXA_DEFAULT_BASE_URL = "https://api.exa.ai"
BRAVE_DEFAULT_BASE_URL = "https://api.search.brave.com"


class SearchProfileHealth(StrEnum):
    __str__ = Enum.__str__
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"


class ProviderCapabilities(StrictModel):
    """Capabilities are tri-state until the provider has been inspected."""

    tool_calling: bool | None = None
    vision: bool | None = None
    json_mode: bool | None = None
    reasoning: bool | None = None
    reasoning_mandatory: bool | None = None
    pdf: bool | None = None
    reasoning_efforts: list[ReasoningEffort] | None = Field(default=None, max_length=7)
    thinking_budget: bool | None = None
    context_window: int | None = Field(
        default=None, strict=True, ge=1024, le=10_000_000
    )
    max_output_tokens: int | None = Field(default=None, strict=True, ge=1, le=1_000_000)
    raw: set[str] = Field(default_factory=set, max_length=64)

    @field_validator("reasoning_efforts")
    @classmethod
    def unique_efforts(
        cls, value: list[ReasoningEffort] | None
    ) -> list[ReasoningEffort] | None:
        return list(dict.fromkeys(value)) if value is not None else None

    def validate_reasoning(self, value: ReasoningOptions | None) -> None:
        if value is None:
            return
        if self.reasoning_mandatory is True and value.effort == "none":
            raise ValueError("This model requires reasoning")
        if self.reasoning is False and (
            value.effort not in {None, "none"} or value.thinking_budget is not None
        ):
            raise ValueError("This model does not support reasoning")
        if value.thinking_budget is not None and self.thinking_budget is False:
            raise ValueError("This model does not support a thinking budget")
        if (
            value.effort is not None
            and self.reasoning_efforts is not None
            and value.effort not in self.reasoning_efforts
        ):
            raise ValueError(
                "This model does not support the selected reasoning effort"
            )

    @field_validator("raw")
    @classmethod
    def validate_raw(cls, value: set[str]) -> set[str]:
        normalized = {item.strip().lower() for item in value if item.strip()}
        if any(len(item) > 100 for item in normalized):
            raise ValueError("capability names must not exceed 100 characters")
        return normalized

    @classmethod
    def from_names(
        cls, names: list[str] | set[str] | tuple[str, ...]
    ) -> ProviderCapabilities:
        """Build from a provider's capability list, preserving the tri-state.

        An empty list means the provider told us nothing -- older Ollama daemons
        omit `capabilities` from /api/show entirely -- so every field stays None,
        meaning "unknown". Collapsing that to False was a real defect: the value
        is persisted onto the profile, and OllamaClient.stream() refuses tools
        outright when tool_calling is False, so a single Test against an older
        daemon permanently bricked the profile with a message claiming the model
        does not support tool calling. False is now only ever reported when the
        provider did send a list and that capability was absent from it.
        """
        normalized = {str(name).strip().lower() for name in names if str(name).strip()}
        if not normalized:
            return cls()
        return cls(
            tool_calling=("tools" in normalized or "tool_calling" in normalized),
            vision=("vision" in normalized),
            reasoning=("thinking" in normalized or "reasoning" in normalized),
            raw=normalized,
        )


def normalize_provider_base_url(kind: ProviderKind | str, value: str | None) -> str:
    """Return a canonical provider endpoint after conservative SSRF checks.

    Provider endpoints are user-controlled but are contacted by a privileged
    local process.  Ollama is therefore restricted to loopback. Cloud adapters
    require HTTPS and reject literal non-public addresses and common private DNS
    suffixes. Query strings, fragments, and embedded credentials are never valid
    provider configuration.
    """

    provider_kind = ProviderKind(kind)
    defaults = {
        ProviderKind.OLLAMA: OLLAMA_DEFAULT_BASE_URL,
        ProviderKind.OPENROUTER: OPENROUTER_DEFAULT_BASE_URL,
    }
    if not value and provider_kind not in defaults:
        raise ValueError("base_url is required")
    raw = (value or defaults[provider_kind]).strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("base_url must be an absolute http(s) URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("base_url must not contain credentials")
    if parts.query or parts.fragment:
        raise ValueError("base_url must not contain a query string or fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("base_url contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("base_url contains an invalid port")

    hostname = parts.hostname.rstrip(".").lower()
    try:
        hostname = hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(
            "base_url contains an invalid internationalized hostname"
        ) from exc
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    path = parts.path.rstrip("/")

    if provider_kind not in ACTIVE_PROVIDER_KINDS:
        # A retired kind: only archived rows and old conversation snapshots
        # carry one, and no adapter can be built for it. Validated as stored,
        # so they keep loading; nothing ever connects to them.
        host_for_url = f"[{hostname}]" if ":" in hostname else hostname
        netloc = f"{host_for_url}:{port}" if port is not None else host_for_url
        return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))
    if provider_kind is ProviderKind.OLLAMA:
        if hostname != "localhost" and not (address and address.is_loopback):
            raise ValueError(
                "Ollama base_url must use localhost or a loopback IP address"
            )
        if parts.path not in {"", "/"}:
            raise ValueError("Ollama base_url must not contain an API path")
    else:
        if parts.scheme != "https":
            raise ValueError("cloud provider base_url must use HTTPS")
        if hostname == "localhost" or hostname.endswith(_BLOCKED_HOST_SUFFIXES):
            raise ValueError("cloud provider base_url must not target a local hostname")
        if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9.]+)", hostname, flags=re.IGNORECASE):
            raise ValueError(
                "cloud provider base_url must not use an ambiguous numeric hostname"
            )
        if address and not address.is_global:
            raise ValueError("cloud provider base_url must use a public address")

    # urlsplit lower-cases ``hostname`` but preserves user spelling in netloc.
    # Rebuild it to canonicalize host and remove a trailing slash only.
    host_for_url = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host_for_url}:{port}" if port is not None else host_for_url
    if provider_kind is ProviderKind.OPENROUTER:
        if hostname != "openrouter.ai":
            raise ValueError(
                "OpenRouter profiles must use the official openrouter.ai API host"
            )
        if port not in {None, 443}:
            raise ValueError("OpenRouter profiles must use the standard HTTPS port")
        if path in {"", "/models", "/api/v1/models"}:
            path = "/api/v1"
        elif path != "/api/v1":
            raise ValueError("OpenRouter base_url must be https://openrouter.ai/api/v1")
    return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))


def normalize_search_base_url(kind: SearchProfileKind | str, value: str | None) -> str:
    """Canonicalize a search endpoint without enabling credential exfiltration.

    Tavily keys may only be sent to Tavily's official HTTPS API, and DuckDuckGo
    is pinned to its public HTML endpoint (no override at all). SearXNG is
    self-hosted by definition, so loopback/private HTTP endpoints are the
    *expected* configuration — the same trust decision already made for the
    local Ollama endpoint. SSRF exposure for that kind stays bounded because the
    URL is set only by the authenticated local user through settings REST, no
    stored credential is ever attached to search
    requests, cloud metadata hosts and link-local/multicast/reserved addresses
    remain hard-blocked, and every response is size/time-bounded. Credential-
    bearing URLs, ambiguous numeric hosts, queries, and fragments are rejected
    for every kind.
    """

    search_kind = SearchProfileKind(kind)
    defaults = {
        SearchProfileKind.TAVILY: TAVILY_DEFAULT_BASE_URL,
        SearchProfileKind.SEARXNG: SEARXNG_DEFAULT_BASE_URL,
        SearchProfileKind.DUCKDUCKGO: DUCKDUCKGO_DEFAULT_BASE_URL,
        SearchProfileKind.EXA: EXA_DEFAULT_BASE_URL,
        SearchProfileKind.BRAVE: BRAVE_DEFAULT_BASE_URL,
    }
    default = defaults[search_kind]
    raw = (value or default).strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("base_url must be an absolute http(s) URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("base_url must not contain credentials")
    if parts.query or parts.fragment:
        raise ValueError("base_url must not contain a query string or fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("base_url contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("base_url contains an invalid port")

    hostname = parts.hostname.rstrip(".").lower()
    try:
        hostname = hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(
            "base_url contains an invalid internationalized hostname"
        ) from exc
    if hostname in _METADATA_HOSTS:
        raise ValueError("base_url must not target a cloud metadata service")
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9.]+)", hostname, flags=re.IGNORECASE):
        # Plain IPv4 remains valid; unusual numeric forms such as 2130706433 and
        # shortened dotted forms must not be interpreted differently by clients.
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError as exc:
            raise ValueError(
                "base_url must not use an ambiguous numeric hostname"
            ) from exc
    else:
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None

    path = parts.path.rstrip("/")
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise ValueError("base_url path must not contain traversal segments")

    if search_kind is SearchProfileKind.TAVILY:
        if parts.scheme != "https" or hostname != "api.tavily.com":
            raise ValueError("Tavily base_url must use the official HTTPS API host")
        if port not in {None, 443}:
            raise ValueError("Tavily base_url must use the standard HTTPS port")
        if path not in {"", "/search"}:
            raise ValueError("Tavily base_url must not contain a custom API path")
        return TAVILY_DEFAULT_BASE_URL

    for pinned_kind, pinned_url, label in (
        (SearchProfileKind.EXA, EXA_DEFAULT_BASE_URL, "Exa"),
        (SearchProfileKind.BRAVE, BRAVE_DEFAULT_BASE_URL, "Brave"),
    ):
        if search_kind is pinned_kind:
            if (
                parts.scheme != "https"
                or hostname != urlsplit(pinned_url).hostname
                or port not in {None, 443}
                or path not in {"", "/search", "/res/v1/web/search"}
            ):
                raise ValueError(
                    f"{label} base_url must use the official HTTPS API host"
                )
            return pinned_url

    if search_kind is SearchProfileKind.DUCKDUCKGO:
        if parts.scheme != "https" or hostname != "html.duckduckgo.com":
            raise ValueError("DuckDuckGo base_url is fixed and cannot be overridden")
        if port not in {None, 443} or path not in {"", "/html"}:
            raise ValueError("DuckDuckGo base_url is fixed and cannot be overridden")
        return DUCKDUCKGO_DEFAULT_BASE_URL

    kind_label = "SearXNG"
    if (
        address is not None
        and not address.is_loopback
        and (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
        )
    ):
        raise ValueError(f"{kind_label} base_url targets an unsafe address")
    local_http = bool(
        hostname == "localhost"
        or hostname.endswith(_BLOCKED_HOST_SUFFIXES)
        or "." not in hostname
        or (address is not None and (address.is_loopback or address.is_private))
    )
    if parts.scheme == "http" and not local_http:
        raise ValueError(f"public {kind_label} base_url must use HTTPS")
    if path.endswith("/search"):
        path = path[:-7].rstrip("/")
    host_for_url = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host_for_url}:{port}" if port is not None else host_for_url
    return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))


class ProviderProfile(StrictModel):
    id: str = Field(
        default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=64
    )
    name: str = Field(min_length=1, max_length=100)
    kind: ProviderKind
    base_url: str | None = Field(default=None, max_length=2_048)
    model: str = Field(default="", max_length=200)
    secret_ref: str | None = Field(default=None, max_length=256, repr=False)
    context_window: int = Field(default=32_768, ge=1_024, le=10_000_000)
    max_output_tokens: int = Field(default=4_096, ge=1, le=1_000_000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)
    reasoning: ReasoningOptions | None = None
    enabled: bool = True
    archived: bool = False
    last_health: ProviderHealth = ProviderHealth.UNKNOWN
    last_error: str | None = Field(default=None, max_length=2_000)
    last_checked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def drop_retired_fields(cls, value: Any) -> Any:
        # The vLLM runtime settings went with vLLM (ADR-035); a provider
        # snapshot stored on an older conversation may still carry them.
        if isinstance(value, dict) and "runtime" in value:
            return {key: item for key, item in value.items() if key != "runtime"}
        return value

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _PROFILE_ID.fullmatch(value):
            raise ValueError("id must contain only letters, numbers, '.', '_' or '-'")
        return value

    @field_validator("secret_ref")
    @classmethod
    def validate_secret_ref(cls, value: str | None) -> str | None:
        if value is not None and not _SECRET_REF.fullmatch(value):
            raise ValueError(
                "secret_ref must be an opaque keyring, memory, or env reference"
            )
        return value

    @model_validator(mode="after")
    def normalize_and_validate(self) -> ProviderProfile:
        self.capabilities.validate_reasoning(self.reasoning)
        # Bypass assignment validation here to avoid recursively re-entering
        # this model validator while storing the canonical form.
        object.__setattr__(
            self, "base_url", normalize_provider_base_url(self.kind, self.base_url)
        )
        if self.kind is ProviderKind.OLLAMA and self.secret_ref is not None:
            raise ValueError(
                "local provider profiles do not accept API-key credentials"
            )
        return self


class ProviderProfileCreate(StrictModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    kind: ActiveProviderKind
    base_url: str | None = Field(default=None, max_length=2_048)
    model: str = Field(default="", max_length=200)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    context_window: int = Field(default=32_768, ge=1_024, le=10_000_000)
    max_output_tokens: int = Field(default=4_096, ge=1, le=1_000_000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)
    reasoning: ReasoningOptions | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_active_kind(self) -> ProviderProfileCreate:
        if self.kind not in ACTIVE_PROVIDER_KINDS:
            raise ValueError("choose a supported provider type")
        object.__setattr__(
            self, "base_url", normalize_provider_base_url(self.kind, self.base_url)
        )
        return self


class ProviderProfileUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, max_length=2_048)
    model: str | None = Field(default=None, max_length=200)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    clear_api_key: bool = False
    context_window: int | None = Field(default=None, ge=1_024, le=10_000_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    capabilities: ProviderCapabilities | None = None
    reasoning: ReasoningOptions | None = None
    enabled: bool | None = None


class ProviderProfilePublic(StrictModel):
    id: str
    name: str
    kind: ActiveProviderKind
    base_url: str
    model: str
    context_window: int
    max_output_tokens: int
    temperature: float
    capabilities: ProviderCapabilities
    reasoning: ReasoningOptions | None = None
    enabled: bool
    last_health: ProviderHealth
    last_error: str | None
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime
    api_key_configured: bool = False
    api_key_masked: str | None = None

    @classmethod
    def from_profile(
        cls, profile: ProviderProfile, *, credential_available: bool | None = None
    ) -> ProviderProfilePublic:
        configured = (
            bool(profile.secret_ref)
            if credential_available is None
            else credential_available
        )
        data = profile.model_dump(exclude={"secret_ref", "archived"})
        data["api_key_configured"] = configured
        data["api_key_masked"] = "********" if configured else None
        return cls.model_validate(data)


#: Search-profile fields that only Perplexica used (ADR-037). A profile
#: snapshot stored on an older research run may still carry them.
_RETIRED_SEARCH_FIELDS = frozenset(
    {
        "chat_provider",
        "chat_model",
        "embedding_provider",
        "embedding_model",
        "optimization_mode",
        "sources",
        "system_instructions",
    }
)


def _drop_retired_search_fields(value: Any) -> Any:
    if isinstance(value, dict) and _RETIRED_SEARCH_FIELDS & value.keys():
        return {
            key: item
            for key, item in value.items()
            if key not in _RETIRED_SEARCH_FIELDS
        }
    return value


class SearchProfile(StrictModel):
    """Persisted search configuration containing only an opaque secret reference."""

    id: str = Field(
        default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=64
    )
    name: str = Field(min_length=1, max_length=100)
    kind: SearchProfileKind
    base_url: str | None = Field(default=None, max_length=2_048)
    secret_ref: str | None = Field(default=None, max_length=256, repr=False)
    max_results: int = Field(default=10, ge=1, le=100)
    timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    enabled: bool = True
    last_health: SearchProfileHealth = SearchProfileHealth.UNKNOWN
    last_error: str | None = Field(default=None, max_length=2_000)
    last_checked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def drop_retired_fields(cls, value: Any) -> Any:
        return _drop_retired_search_fields(value)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _PROFILE_ID.fullmatch(value):
            raise ValueError("id must contain only letters, numbers, '.', '_' or '-'")
        return value

    @field_validator("secret_ref")
    @classmethod
    def validate_secret_ref(cls, value: str | None) -> str | None:
        if value is not None and not _SECRET_REF.fullmatch(value):
            raise ValueError(
                "secret_ref must be an opaque keyring, memory, or env reference"
            )
        return value

    @model_validator(mode="after")
    def normalize_and_validate(self) -> SearchProfile:
        object.__setattr__(
            self, "base_url", normalize_search_base_url(self.kind, self.base_url)
        )
        if self.kind not in KEYED_SEARCH_KINDS and self.secret_ref is not None:
            raise ValueError(
                f"{self.kind.value} profiles do not accept API-key credentials"
            )
        return self


class SearchProfileCreate(StrictModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    kind: SearchProfileKind
    base_url: str | None = Field(default=None, max_length=2_048)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    max_results: int = Field(default=10, ge=1, le=100)
    timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    enabled: bool = True


class SearchProfileUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, max_length=2_048)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    clear_api_key: bool = False
    max_results: int | None = Field(default=None, ge=1, le=100)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=120.0)
    enabled: bool | None = None

    @model_validator(mode="after")
    def validate_key_action(self) -> SearchProfileUpdate:
        if self.api_key is not None and self.clear_api_key:
            raise ValueError("api_key and clear_api_key cannot be used together")
        return self


class SearchProfilePublic(StrictModel):
    id: str
    name: str
    kind: SearchProfileKind
    base_url: str
    max_results: int
    timeout_seconds: float
    enabled: bool
    last_health: SearchProfileHealth
    last_error: str | None
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime
    api_key_configured: bool = False
    api_key_masked: str | None = None

    @classmethod
    def from_profile(
        cls, profile: SearchProfile, *, credential_available: bool | None = None
    ) -> SearchProfilePublic:
        configured = (
            bool(profile.secret_ref)
            if credential_available is None
            else credential_available
        )
        data = profile.model_dump(exclude={"secret_ref"})
        data["api_key_configured"] = configured
        data["api_key_masked"] = "********" if configured else None
        return cls.model_validate(data)


class WorkspacePermissionMode(StrEnum):
    __str__ = Enum.__str__
    #: Ask: the agent reads and answers; it changes nothing and runs nothing.
    ASK_ONLY = "ask_only"
    #: Plan: as Ask, and it writes a plan the user approves, to continue as Edit or
    #: Auto.
    STRICT = "strict"
    #: Edit: edits and commands are approved one by one.
    SUPERVISED = "supervised"
    #: Auto: edits apply and safe commands run; deletes, other commands and network
    #: ask.
    AUTO_EDIT = "auto_edit"
    #: Full auto: everything except the built-in denylist runs (and, with an
    #: allowlist, anything not on it asks). A workspace option, not on the picker.
    FULL = "full"


class PermissionDecision(StrEnum):
    __str__ = Enum.__str__
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PermissionCapability(StrEnum):
    __str__ = Enum.__str__
    FILESYSTEM_READ = "filesystem_read"
    FILESYSTEM_WRITE = "filesystem_write"
    FILESYSTEM_DELETE = "filesystem_delete"
    TERMINAL_ACCESS = "terminal_access"
    SHELL_COMMANDS = "shell_commands"
    CODE_EXECUTION = "code_execution"
    PACKAGE_INSTALLATION = "package_installation"
    GIT_READ = "git_read"
    GIT_WRITE = "git_write"
    GIT_REMOTE = "git_remote"
    BROWSER_AUTOMATION = "browser_automation"
    MCP_SERVERS = "mcp_servers"
    EXTERNAL_APIS = "external_apis"
    LOCAL_MODELS = "local_models"
    #: Looking at and acting in the user's own apps (3.0, PLAN D4). Never "allow"
    #: in a preset: what makes an app's actions automatic is the user's grant for
    #: that app, never a mode.
    COMPUTER_USE = "computer_use"


#: Capabilities that reach beyond the folder: the user's apps, a browser, and
#: other programs' tools. Ask and Plan deny them, and every other mode asks, Full
#: included, so a mode alone never lets them run unattended.
_NEVER_ALLOWED_BY_MODE = (
    PermissionCapability.BROWSER_AUTOMATION,
    PermissionCapability.MCP_SERVERS,
    PermissionCapability.COMPUTER_USE,
)


def permission_preset(
    mode: WorkspacePermissionMode,
) -> dict[PermissionCapability, PermissionDecision]:
    """Return a complete policy for one compatibility preset."""

    policy = {
        capability: PermissionDecision.DENY for capability in PermissionCapability
    }
    policy[PermissionCapability.FILESYSTEM_READ] = PermissionDecision.ALLOW
    policy[PermissionCapability.GIT_READ] = PermissionDecision.ALLOW
    policy[PermissionCapability.LOCAL_MODELS] = PermissionDecision.ALLOW
    if mode in (WorkspacePermissionMode.ASK_ONLY, WorkspacePermissionMode.STRICT):
        # Ask and Plan: read-only for the agent. Writes, deletes, commands and
        # repository changes are denied rather than asked about, so a planning
        # session cannot drift into changing things. The user's own terminal
        # and web research stay available behind a question.
        for capability in (
            PermissionCapability.TERMINAL_ACCESS,
            PermissionCapability.EXTERNAL_APIS,
        ):
            policy[capability] = PermissionDecision.ASK
        return policy
    if mode is WorkspacePermissionMode.AUTO_EDIT:
        policy[PermissionCapability.FILESYSTEM_WRITE] = PermissionDecision.ALLOW
        for capability in (
            PermissionCapability.FILESYSTEM_DELETE,
            PermissionCapability.TERMINAL_ACCESS,
            PermissionCapability.SHELL_COMMANDS,
            PermissionCapability.CODE_EXECUTION,
            PermissionCapability.PACKAGE_INSTALLATION,
            PermissionCapability.GIT_WRITE,
            PermissionCapability.GIT_REMOTE,
            *_NEVER_ALLOWED_BY_MODE,
            PermissionCapability.EXTERNAL_APIS,
        ):
            policy[capability] = PermissionDecision.ASK
        return policy
    if mode is WorkspacePermissionMode.SUPERVISED:
        for capability in (
            PermissionCapability.FILESYSTEM_WRITE,
            PermissionCapability.FILESYSTEM_DELETE,
            PermissionCapability.TERMINAL_ACCESS,
            PermissionCapability.SHELL_COMMANDS,
            PermissionCapability.CODE_EXECUTION,
            PermissionCapability.PACKAGE_INSTALLATION,
            PermissionCapability.GIT_WRITE,
            PermissionCapability.GIT_REMOTE,
            *_NEVER_ALLOWED_BY_MODE,
            PermissionCapability.EXTERNAL_APIS,
        ):
            policy[capability] = PermissionDecision.ASK
        return policy
    for capability in PermissionCapability:
        policy[capability] = PermissionDecision.ALLOW
    # Full mode grants workspace autonomy, not implicit network exfiltration, and
    # not the user's apps, browser or other programs' tools.
    for capability in (
        PermissionCapability.GIT_REMOTE,
        *_NEVER_ALLOWED_BY_MODE,
        PermissionCapability.EXTERNAL_APIS,
    ):
        policy[capability] = PermissionDecision.ASK
    return policy


ToolPermissionMap = dict[
    Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")],
    PermissionDecision,
]


class PermissionSettings(StrictModel):
    tool_overrides: ToolPermissionMap = Field(default_factory=dict, max_length=64)
    workspace_tools: dict[
        Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
        Annotated[ToolPermissionMap, Field(max_length=64)],
    ] = Field(default_factory=dict, max_length=1_000)
    tool_timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)
    approval_timeout_seconds: float = Field(default=600.0, ge=10.0, le=3_600.0)
    defaults: dict[PermissionCapability, PermissionDecision] = Field(
        default_factory=lambda: permission_preset(WorkspacePermissionMode.SUPERVISED)
    )
    #: Full-auto command prefixes (``npm test``, ``pytest``). Empty means every
    #: command not on the built-in denylist runs; otherwise others ask first.
    command_allowlist: list[Annotated[str, Field(min_length=1, max_length=200)]] = (
        Field(default_factory=list, max_length=200)
    )
    #: Per-workspace command prefixes that run without asking in Edit and Auto, added
    #: by "Always allow" in the approval dialog and removable in Settings.
    workspace_commands: dict[
        Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=200)]],
            Field(max_length=200),
        ],
    ] = Field(default_factory=dict, max_length=1_000)
    #: Run detected project checks after a turn that edited files (5.5).
    auto_verify: bool = True
    #: Verification rounds the agent may spend fixing failures in one turn.
    auto_verify_rounds: int = Field(default=2, ge=0, le=5)
    #: Per-workspace check commands replacing the detected ones.
    verify_commands: dict[
        Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=500)]],
            Field(max_length=10),
        ],
    ] = Field(default_factory=dict, max_length=1_000)

    @model_validator(mode="after")
    def fill_missing_capabilities(self) -> PermissionSettings:
        object.__setattr__(
            self,
            "defaults",
            {
                **permission_preset(WorkspacePermissionMode.SUPERVISED),
                **self.defaults,
            },
        )
        return self


class ExecutionProfile(StrEnum):
    __str__ = Enum.__str__
    NO_EXEC = "no_exec"
    DOCKER = "docker"
    TRUSTED_HOST = "trusted_host"


class WorkspaceProfile(StrictModel):
    id: str = Field(
        default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=64
    )
    name: str = Field(min_length=1, max_length=100)
    path: Path
    permission_mode: WorkspacePermissionMode = WorkspacePermissionMode.SUPERVISED
    execution_profile: ExecutionProfile = ExecutionProfile.NO_EXEC
    trusted: bool = False
    research_enabled: bool = False
    permission_overrides: dict[PermissionCapability, PermissionDecision] = Field(
        default_factory=dict
    )
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _PROFILE_ID.fullmatch(value):
            raise ValueError("id must contain only letters, numbers, '.', '_' or '-'")
        return value

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: Path) -> Path:
        if len(str(value)) > 4_096:
            raise ValueError("workspace path must not exceed 4096 characters")
        expanded = value.expanduser()
        try:
            resolved = expanded.resolve(strict=False)
        except OSError:
            # A locked or failing drive. The folder shows as unavailable; raised
            # here, one such project kept all of Flow from opening.
            resolved = Path(os.path.abspath(expanded))
        if not resolved.is_absolute():
            raise ValueError("workspace path must be absolute")
        return resolved

    @model_validator(mode="after")
    def validate_trust(self) -> WorkspaceProfile:
        if self.execution_profile is ExecutionProfile.TRUSTED_HOST and not self.trusted:
            raise ValueError("trusted_host execution requires trusted=true")
        return self


class WorkspaceProfileCreate(StrictModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    path: Path
    permission_mode: WorkspacePermissionMode = WorkspacePermissionMode.SUPERVISED
    execution_profile: ExecutionProfile = ExecutionProfile.NO_EXEC
    trusted: bool = False
    research_enabled: bool = False
    permission_overrides: dict[PermissionCapability, PermissionDecision] = Field(
        default_factory=dict
    )


class WorkspaceProfileUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    permission_mode: WorkspacePermissionMode | None = None
    execution_profile: ExecutionProfile | None = None
    trusted: bool | None = None
    research_enabled: bool | None = None
    permission_overrides: dict[PermissionCapability, PermissionDecision] | None = None


class WorkspacePermissionSettings(StrictModel):
    overrides: dict[PermissionCapability, PermissionDecision] = Field(
        default_factory=dict
    )


AccessGrantKind = Literal["folder", "app"]
AccessGrantLevel = Literal["read", "edit", "edit_commands", "look", "act"]
_LEVELS_BY_KIND: dict[str, frozenset[str]] = {
    "folder": frozenset({"read", "edit", "edit_commands"}),
    "app": frozenset({"look", "act"}),
}


class AccessGrantRecord(StrictModel):
    """A folder or app grant the user chose to keep, as settings v16 stores it.

    Only "always" grants are stored: grants for one chat or one task live in
    memory and end with it. ``app/access/grants.py`` normalises the target before
    a record is made, so this only checks the record's own shape.
    """

    # A path's spaces are part of its name; stripping them would name another
    # folder.
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, str_strip_whitespace=False
    )

    id: str = Field(
        default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=64
    )
    kind: AccessGrantKind
    #: A canonical folder path, or an app's key: its exe name or its AUMID.
    target: str = Field(min_length=1, max_length=4_096)
    level: AccessGrantLevel
    scope: Literal["always"] = "always"
    #: What the user sees for an app ("Notepad"). Folders show their path.
    display_name: str = Field(default="", max_length=200)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _PROFILE_ID.fullmatch(value):
            raise ValueError("id must contain only letters, numbers, '.', '_' or '-'")
        return value

    @model_validator(mode="after")
    def level_fits_kind(self) -> AccessGrantRecord:
        if self.level not in _LEVELS_BY_KIND[self.kind]:
            raise ValueError(f"'{self.level}' is not a level for a {self.kind} grant")
        if "\x00" in self.target:
            raise ValueError("a grant's target must not contain a NUL character")
        return self


def https_or_loopback(url: str) -> bool:
    """Whether ``url`` is encrypted, or never leaves this computer.

    The host is compared, not the start of the address:
    ``http://localhost.example.com`` and ``http://localhost@example.com`` begin
    like this computer's and are not.
    """

    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme == "https":
        return bool(host)
    return parts.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}


McpPermission = Literal["always", "ask", "block"]


class McpToolRecord(StrictModel):
    """One tool of an MCP server, as it was approved (app/mcp/catalog.py)."""

    name: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2_000)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    read_only: bool = False
    destructive: bool = True
    idempotent: bool = False
    open_world: bool = True
    #: The hash the tool was approved by; a server that changes the tool's
    #: description or schema is refused until the user reviews it.
    pin: str = Field(pattern=r"^[0-9a-f]{64}$")
    permission: McpPermission = "ask"


class McpServerRecord(StrictModel):
    """An MCP server the user added, or a built-in connector they turned on."""

    id: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=80)
    transport: Literal["stdio", "http", "builtin"]
    command: str = Field(default="", max_length=1_024)
    args: list[str] = Field(default_factory=list, max_length=64)
    #: Environment values that are not secret.
    env: dict[str, str] = Field(default_factory=dict)
    #: Environment values that are: the name, and its secret store reference.
    secret_env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = Field(default=None, max_length=4_096)
    url: str = Field(default="", max_length=2_048)
    #: An OAuth client id, for a server that does not register clients itself.
    client_id: str | None = Field(default=None, max_length=256)
    enabled: bool = True
    #: Tools that send, post or delete may run; each still asks.
    sending: bool = False
    tools: list[McpToolRecord] = Field(default_factory=list, max_length=500)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def reachable(self) -> McpServerRecord:
        if self.transport == "stdio" and not self.command.strip():
            raise ValueError("a stdio server needs a command")
        if self.transport == "http" and not https_or_loopback(self.url):
            raise ValueError("a remote server must be reached over https")
        if len(self.env) + len(self.secret_env) > 64:
            raise ValueError("at most 64 environment values")
        return self


class AgentLimits(StrictModel):
    compaction_provider_id: str | None = Field(default=None, max_length=64)
    pricing_overrides: dict[
        Annotated[str, Field(min_length=1, max_length=266)], PriceRates
    ] = Field(default_factory=dict, max_length=256)
    max_turns: int = Field(default=20, ge=1, le=200)
    context_window: int = Field(default=32_768, ge=1_024, le=10_000_000)
    max_output_tokens: int = Field(default=4_096, ge=1, le=1_000_000)
    retry_count: int = Field(default=3, ge=0, le=10)


class ResearchSettings(StrictModel):
    selected_search_profile_id: str | None = Field(default=None, max_length=64)
    # Literal, not a patterned `str`: both reject exactly the same values, but a
    # pattern is erased to a bare `string` in the OpenAPI schema, so the generated
    # client contract could not express the constraint the backend already enforces.
    search_backend: Literal[
        "disabled", "tavily", "searxng", "duckduckgo", "exa", "brave"
    ] = "disabled"
    searxng_base_url: str | None = None
    max_sources: int = Field(default=20, ge=1, le=200)
    fetch_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    # The built-in no-key DuckDuckGo fallback keeps research working when the
    # selected profile is down or nothing is configured yet.
    fallback_enabled: bool = True
    fallback_cooldown_seconds: float = Field(default=120.0, ge=10.0, le=3_600.0)
    #: Standard does moderate research, Deep goes deep (ADR-058).
    default_preset: Literal["standard", "deep"] = "standard"
    #: An answer in the chat, or a report whose shape (comparison, review,
    #: fact-check) follows from the question (ADR-058).
    default_format: Literal["chat", "detailed"] = "chat"
    #: US$ one research run may spend on an API model.
    max_cost_usd: float = Field(default=0.50, ge=0.0, le=50.0)
    #: Retired with plan review and clarifying questions (ADR-040): runs no
    #: longer pause. Kept so saved settings still load; not read.
    review_plan: bool = True
    clarify: bool = True
    #: A cheaper provider profile for the parallel workers; None uses the
    #: conversation's model.
    worker_provider_id: str | None = Field(default=None, max_length=64)
    #: Web search in every mode (ADR-057): off, ask before each search (each
    #: round of searches in Research), or auto. Chosen in the chat box.
    web_search: Literal["off", "ask", "auto"] = "ask"

    @field_validator("default_preset", mode="before")
    @classmethod
    def retire_quick(cls, value: Any) -> Any:
        # Quick became Standard when research moved to two timed modes.
        return "standard" if value == "quick" else value

    @field_validator("default_format", mode="before")
    @classmethod
    def retire_report_shapes(cls, value: Any) -> Any:
        # The three report shapes became one Report (ADR-058); the question
        # now picks the shape. "brief" was the chat answer.
        if value in {"comparison", "literature", "fact_check"}:
            return "detailed"
        return "chat" if value == "brief" else value

    @field_validator("search_backend", mode="before")
    @classmethod
    def retire_perplexica(cls, value: Any) -> Any:
        # Perplexica was removed (ADR-037); migration v13 rewrites a stored
        # choice, and this covers a payload imported from an older install.
        return "disabled" if value == "perplexica" else value


class CodeGraphSettings(StrictModel):
    """The workspace code graph (ADR-029): parsed locally with tree-sitter.

    The index lives in app data, never in the repository, and no model or
    network is involved. ``auto_update`` keeps it current with a file watcher;
    without it the graph refreshes only on the agent's own edits and on Rebuild.
    """

    #: Fields from the graphify integration this replaced. Saved settings that
    #: still carry them load cleanly; the values have no meaning any more.
    _RETIRED: ClassVar[frozenset[str]] = frozenset(
        {
            "binary_path",
            "auto_build",
            "update_debounce_seconds",
            "build_timeout_seconds",
        }
    )

    enabled: bool = True
    auto_update: bool = True
    #: Give the coding agent a compact map of the repository (its most
    #: connected files and their main definitions) at the start of each
    #: conversation; about 1,500 tokens per request. Off by default: on a small
    #: local model it cost more tasks than it won (ADR-054).
    repo_map: bool = False

    @model_validator(mode="before")
    @classmethod
    def drop_retired_fields(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: v for k, v in value.items() if k not in cls._RETIRED}
        return value


class PrivacySettings(StrictModel):
    retain_history: bool = True
    history_retention_days: int = Field(default=90, ge=1, le=3_650)
    audit_enabled: bool = True
    audit_retention_days: int = Field(default=30, ge=1, le=3_650)
    vector_memory_enabled: bool = False
    tool_output_retention_days: int = Field(default=7, ge=1, le=90)


class VectorMemorySettings(StrictModel):
    enabled: bool = False
    #: Where the vectors live.
    #:
    #: "local" embeds Qdrant in this process against a directory under the app's
    #: own data folder, which is the only option that honours "local-first":
    #: `qdrant-client` and FastEmbed already ship and FastEmbed runs its model on
    #: the CPU here, so semantic memory needs nothing installed and no port open.
    #: "server" is the original behaviour and remains available for anyone who
    #: already runs Qdrant. New installs default to local; existing enabled
    #: installs are migrated to "server", because that is what they were.
    backend: Literal["local", "server"] = "local"
    url: str = Field(default=QDRANT_DEFAULT_URL, max_length=2_048)
    collection_prefix: str = Field(
        default="open_friday_memory",
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5", min_length=1, max_length=300
    )
    timeout_seconds: float = Field(default=10.0, ge=1.0, le=120.0)
    api_key_configured: bool = False

    @field_validator("url")
    @classmethod
    def normalize_qdrant_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("Qdrant URL must be an absolute http(s) URL")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError(
                "Qdrant URL must not contain credentials, query, or fragment"
            )
        try:
            port = parts.port
        except ValueError as exc:
            raise ValueError("Qdrant URL contains an invalid port") from exc
        hostname = parts.hostname.rstrip(".").lower()
        try:
            hostname = hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise ValueError("Qdrant URL contains an invalid hostname") from exc
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if hostname in _METADATA_HOSTS:
            raise ValueError("Qdrant URL must not target a metadata service")
        if address is not None and (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
        ):
            raise ValueError("Qdrant URL targets an unsafe address")
        local_target = bool(
            hostname == "localhost"
            or hostname.endswith(_BLOCKED_HOST_SUFFIXES)
            or (address is not None and (address.is_loopback or address.is_private))
        )
        if parts.scheme == "http" and not local_target:
            raise ValueError("non-local Qdrant endpoints must use HTTPS")
        path = parts.path.rstrip("/")
        if any(segment in {".", ".."} for segment in path.split("/")):
            raise ValueError("Qdrant URL path must not contain traversal segments")
        host_for_url = f"[{hostname}]" if ":" in hostname else hostname
        netloc = f"{host_for_url}:{port}" if port is not None else host_for_url
        return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))

    @field_validator("embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,299}", value):
            raise ValueError("embedding_model contains unsupported characters")
        if any(segment in {"", ".", ".."} for segment in value.split("/")):
            raise ValueError("embedding_model must be a canonical model identifier")
        return value


class MemorySecretUpdate(StrictModel):
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    clear_api_key: bool = False

    @model_validator(mode="after")
    def validate_action(self) -> MemorySecretUpdate:
        if self.api_key is not None and self.clear_api_key:
            raise ValueError("api_key and clear_api_key cannot be used together")
        return self


class AppearanceSettings(StrictModel):
    # See ResearchSettings.search_backend for why this is a Literal, not a pattern.
    theme: Literal["system", "light", "dark"] = "system"
    # The palette family and the interactive hue are independent of light/dark
    # and of each other. They were renderer-local until now, which meant the
    # sidebar theme toggle wrote localStorage while App.tsx re-applied the
    # persisted `theme` on every bootstrap -- so the toggle silently reverted.
    # The renderer still mirrors these into localStorage, because the pre-paint
    # script has to read them before the backend is reachable.
    theme_family: Literal["flow", "classic", "aurora", "forest", "sand", "mono"] = (
        "flow"
    )
    accent: Literal["default", "blue", "violet", "teal", "amber", "rose"] = "default"
    reduced_motion: bool = False
    font_scale: float = Field(default=1.0, ge=0.75, le=2.0)

    @field_validator("theme_family", mode="before")
    @classmethod
    def _renamed_family(cls, value: object) -> object:
        # The default family was named after the product, "friday", and
        # settings saved before the rename still say so.
        return "flow" if value == "friday" else value


class DesktopSettings(StrictModel):
    launch_on_startup: bool = False
    restore_window: bool = True
    open_logs_on_error: bool = False
    #: A system notification when a run of more than a minute ends, or a
    #: research plan waits for review, while Flow is in the background.
    notify_when_done: bool = True
    #: The global stop key, in Electron's accelerator syntax. It is held only
    #: while something runs (desktop/electron/activity.cjs).
    stop_key: str = Field(
        default="Control+Alt+Shift+S",
        min_length=3,
        max_length=60,
        pattern=r"^(?:(?:Control|Ctrl|Alt|Shift|Super|CommandOrControl)\+){2,3}"
        r"[A-Z0-9]$",
    )


class AppsSettings(StrictModel):
    """Work's apps (3.0): computer use, Flow's browser, and MCP connections."""

    #: Look at and act in the user's apps (Windows). Off until turned on.
    computer_use: bool = False
    #: Screenshots may be sent to a cloud model: a one-time consent.
    cloud_screenshots: bool = False
    #: Flow's own browser, with a profile of its own, for websites.
    browser: bool = True
    #: MCP connections. Off stops every server at once.
    mcp: bool = True


class ConversationSettings(StrictModel):
    """What one conversation overrides; anything left unset follows the defaults."""

    #: A model id from the conversation's provider; None keeps the profile default.
    model: str | None = Field(default=None, min_length=1, max_length=200)
    effort: ReasoningEffort | None = None
    #: The composer's Think toggle, for a local model that can think; None
    #: follows ``LocalModelSettings.think_by_default``.
    thinking: bool | None = None
    #: Added after the mode's own instructions, never replacing them.
    system_prompt: str | None = Field(default=None, max_length=16_000)
    preset_id: str | None = Field(default=None, max_length=64)


class ConversationPreset(ConversationSettings):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=80)
    preset_id: None = None


class ChatSettings(StrictModel):
    #: Appended to every mode's system prompt ("about me", tone, conventions).
    custom_instructions: str = Field(default="", max_length=8_000)
    presets: list[ConversationPreset] = Field(default_factory=list, max_length=50)
    #: Name new conversations with the model after their first answer.
    auto_titles: bool = True

    @field_validator("presets")
    @classmethod
    def unique_presets(
        cls, value: list[ConversationPreset]
    ) -> list[ConversationPreset]:
        if len({preset.id for preset in value}) != len(value):
            raise ValueError("preset ids must be unique")
        return value


class LocalModelSettings(StrictModel):
    """How Flow runs a model on this computer with Ollama (ADR-036)."""

    #: Start `ollama serve` when nothing answers at the profile's loopback URL.
    start_ollama: bool = True
    #: Let an Ollama that Flow starts use an integrated GPU, which Ollama
    #: leaves off by default. On an Intel Arc it read prompts four times as
    #: fast as the CPU (ADR-036); beside a discrete GPU it is left off, and a
    #: separately run Ollama is not affected.
    use_integrated_gpu: bool = True
    #: Load the selected Ollama model into memory as Flow starts.
    load_on_start: bool = True
    #: The most context a model on this computer is given, whatever
    #: ``AgentLimits.context_window`` allows: Ollama reserves memory for all of
    #: it as it loads the model, used or not.
    context_window: int = Field(default=32_768, ge=1_024, le=10_000_000)
    #: How long a loaded model stays in memory. "until_close" keeps it while
    #: Flow runs and unloads it when Flow exits.
    keep_loaded: Literal["until_close", "until_unloaded", "30m", "5m"] = "until_close"
    #: Read an open conversation into the model's cache before the next message.
    prepare_conversations: bool = True
    #: Let models that can think do so in conversations with no preference.
    think_by_default: bool = False


class AppSettings(StrictModel):
    schema_version: Literal[1] = 1
    onboarding_completed: bool = False
    selected_provider_id: str | None = None
    selected_workspace_id: str | None = None
    default_permission_mode: WorkspacePermissionMode = (
        WorkspacePermissionMode.SUPERVISED
    )
    permissions: PermissionSettings = Field(default_factory=PermissionSettings)
    agent: AgentLimits = Field(default_factory=AgentLimits)
    research: ResearchSettings = Field(default_factory=ResearchSettings)
    local_models: LocalModelSettings = Field(default_factory=LocalModelSettings)
    code_graph: CodeGraphSettings = Field(default_factory=CodeGraphSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    memory: VectorMemorySettings = Field(default_factory=VectorMemorySettings)
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)
    desktop: DesktopSettings = Field(default_factory=DesktopSettings)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    apps: AppsSettings = Field(default_factory=AppsSettings)
    keyboard_shortcuts: dict[str, str] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("keyboard_shortcuts")
    @classmethod
    def validate_shortcuts(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 100:
            raise ValueError("at most 100 keyboard shortcuts may be configured")
        cleaned: dict[str, str] = {}
        for action, shortcut in value.items():
            if (
                not action.strip()
                or len(action) > 100
                or not shortcut.strip()
                or len(shortcut) > 100
            ):
                raise ValueError("shortcut actions and values must be 1-100 characters")
            cleaned[action.strip()] = shortcut.strip()
        return cleaned


class ModelInfo(StrictModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=500)
    context_window: int | None = Field(
        default=None, strict=True, ge=1024, le=10_000_000
    )
    max_output_tokens: int | None = Field(default=None, strict=True, ge=1, le=1_000_000)
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)
    size: int | None = None
    modified_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    pricing: dict[str, str] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def apply_limits(self) -> ModelInfo:
        limits = {}
        if self.context_window is not None:
            limits["context_window"] = self.context_window
        if self.max_output_tokens is not None:
            limits["max_output_tokens"] = self.max_output_tokens
        object.__setattr__(
            self, "capabilities", self.capabilities.model_copy(update=limits)
        )
        return self

    @field_validator("pricing", mode="before")
    @classmethod
    def safe_pricing(cls, value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        result = {}
        for key in (
            "prompt",
            "completion",
            "image",
            "input_cache_read",
            "input_cache_write",
        ):
            price = value.get(key)
            if not isinstance(price, str) or len(price) > 32:
                continue
            try:
                number = Decimal(price)
            except InvalidOperation:
                continue
            if number.is_finite() and 0 <= number <= 1000:
                result[key] = price
        return result


class ProviderTestResult(StrictModel):
    ok: bool
    provider_id: str
    checked_at: datetime = Field(default_factory=utc_now)
    message: str
    # ProviderError.code, carried through so the UI can tell "the daemon is not
    # running" from "the model is not pulled" from "the key was rejected".
    # Without it the only signal was prose, which callers had to substring-match.
    code: str | None = Field(default=None, max_length=100)
    models: list[ModelInfo] = Field(default_factory=list)
    # True only when a real streamed completion was performed. Discovering a
    # model list proves the endpoint answers, not that inference works.
    inference_verified: bool = False


class ModelCatalog(StrictModel):
    models: list[ModelInfo]


__all__ = [
    "ACTIVE_PROVIDER_KINDS",
    "DUCKDUCKGO_DEFAULT_BASE_URL",
    "OLLAMA_DEFAULT_BASE_URL",
    "OPENROUTER_DEFAULT_BASE_URL",
    "QDRANT_DEFAULT_URL",
    "SEARXNG_DEFAULT_BASE_URL",
    "TAVILY_DEFAULT_BASE_URL",
    "AccessGrantKind",
    "AccessGrantLevel",
    "AccessGrantRecord",
    "ActiveProviderKind",
    "AgentLimits",
    "AppSettings",
    "AppearanceSettings",
    "AppsSettings",
    "CodeGraphSettings",
    "DesktopSettings",
    "ExecutionProfile",
    "LocalModelSettings",
    "McpPermission",
    "McpServerRecord",
    "McpToolRecord",
    "MemorySecretUpdate",
    "ModelInfo",
    "PermissionCapability",
    "PermissionDecision",
    "PermissionSettings",
    "PrivacySettings",
    "ProviderCapabilities",
    "ProviderHealth",
    "ProviderKind",
    "ProviderProfile",
    "ProviderProfileCreate",
    "ProviderProfilePublic",
    "ProviderProfileUpdate",
    "ProviderTestResult",
    "ResearchSettings",
    "SearchProfile",
    "SearchProfileCreate",
    "SearchProfileHealth",
    "SearchProfileKind",
    "SearchProfilePublic",
    "SearchProfileUpdate",
    "VectorMemorySettings",
    "WorkspacePermissionMode",
    "WorkspaceProfile",
    "WorkspaceProfileCreate",
    "WorkspaceProfileUpdate",
    "normalize_provider_base_url",
    "normalize_search_base_url",
    "permission_preset",
    "utc_now",
]
