"""Validated, API-safe settings models.

The persisted models in this module intentionally contain *references* to
credentials, never credential values.  API request models accept ``SecretStr``
values, while response models expose only a boolean and a fixed mask.
"""

from __future__ import annotations

import ipaddress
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
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"
OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
LOCAL_OPENAI_DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"
VLLM_DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
QDRANT_DEFAULT_URL = "http://127.0.0.1:6333"
TAVILY_DEFAULT_BASE_URL = "https://api.tavily.com"
SEARXNG_DEFAULT_BASE_URL = "http://127.0.0.1:8080"
PERPLEXICA_DEFAULT_BASE_URL = "http://127.0.0.1:3000"
DUCKDUCKGO_DEFAULT_BASE_URL = "https://html.duckduckgo.com"

_PROFILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SECRET_REF = re.compile(r"^(?:keyring|memory|env):[A-Za-z0-9_.:-]{1,240}$")
_BLOCKED_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".home", ".lan")
_METADATA_HOSTS = {
    "instance-data.ec2.internal",
    "metadata.azure.internal",
    "metadata.google.internal",
}
_PRIVATE_PROVIDER_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, str_strip_whitespace=True
    )


class ProviderKind(StrEnum):
    __str__ = Enum.__str__
    OLLAMA = "ollama"
    OPENROUTER = "openrouter"
    VLLM = "vllm"
    ANTHROPIC = "anthropic"
    # Historical generic snapshots remain readable; active kinds are explicit.
    OPENAI_COMPATIBLE = "openai_compatible"
    LOCAL_OPENAI_COMPATIBLE = "local_openai_compatible"


ACTIVE_PROVIDER_KINDS = frozenset(
    {
        ProviderKind.OLLAMA,
        ProviderKind.OPENROUTER,
        ProviderKind.VLLM,
        ProviderKind.ANTHROPIC,
        ProviderKind.OPENAI_COMPATIBLE,
    }
)
ActiveProviderKind = Literal[
    ProviderKind.OLLAMA,
    ProviderKind.OPENROUTER,
    ProviderKind.VLLM,
    ProviderKind.ANTHROPIC,
    ProviderKind.OPENAI_COMPATIBLE,
]


class VllmMode(StrEnum):
    __str__ = Enum.__str__
    MANAGED = "managed"
    EXTERNAL = "external"


class VllmRuntimeConfig(StrictModel):
    mode: VllmMode = VllmMode.EXTERNAL
    model_path: Path | None = None
    served_model_name: str = Field(default="", max_length=200)
    chat_template_path: Path | None = None
    tool_call_parser: str | None = Field(
        default=None, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"
    )
    reasoning_parser: str | None = Field(
        default=None, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$"
    )
    tensor_parallel_size: int = Field(default=1, ge=1, le=64)
    gpu_memory_utilization: float = Field(default=0.9, gt=0.0, le=1.0)
    wsl_distribution: str | None = Field(
        default=None, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,99}$"
    )

    @field_validator("served_model_name")
    @classmethod
    def validate_served_model_name(cls, value: str) -> str:
        if value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}", value):
            raise ValueError("served_model_name contains unsupported characters")
        return value

    @field_validator("model_path", "chat_template_path")
    @classmethod
    def normalize_runtime_path(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        if len(str(value)) > 4_096:
            raise ValueError("runtime paths must not exceed 4096 characters")
        return value.expanduser().resolve(strict=False)

    @model_validator(mode="after")
    def isolate_runtime_mode(self) -> VllmRuntimeConfig:
        if self.mode is VllmMode.EXTERNAL:
            object.__setattr__(self, "model_path", None)
            object.__setattr__(self, "chat_template_path", None)
            object.__setattr__(self, "tool_call_parser", None)
            object.__setattr__(self, "reasoning_parser", None)
            object.__setattr__(self, "tensor_parallel_size", 1)
            object.__setattr__(self, "gpu_memory_utilization", 0.9)
            object.__setattr__(self, "wsl_distribution", None)
        return self


class ProviderHealth(StrEnum):
    __str__ = Enum.__str__
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"


class SearchProfileKind(StrEnum):
    __str__ = Enum.__str__
    TAVILY = "tavily"
    SEARXNG = "searxng"
    PERPLEXICA = "perplexica"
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
        ProviderKind.ANTHROPIC: ANTHROPIC_DEFAULT_BASE_URL,
        ProviderKind.OPENROUTER: OPENROUTER_DEFAULT_BASE_URL,
        ProviderKind.OPENAI_COMPATIBLE: OPENAI_DEFAULT_BASE_URL,
        ProviderKind.LOCAL_OPENAI_COMPATIBLE: LOCAL_OPENAI_DEFAULT_BASE_URL,
        ProviderKind.VLLM: VLLM_DEFAULT_BASE_URL,
    }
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

    if provider_kind in {ProviderKind.VLLM, ProviderKind.OPENAI_COMPATIBLE}:
        if hostname in _METADATA_HOSTS:
            raise ValueError("provider base_url must not target a metadata service")
        if address is not None and (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or (address.is_reserved and not address.is_loopback)
        ):
            raise ValueError("provider base_url targets an unsafe address")
        if (
            provider_kind is ProviderKind.OPENAI_COMPATIBLE
            and address is None
            and re.fullmatch(r"(?:0x[0-9a-f]+|[0-9.]+)", hostname, flags=re.IGNORECASE)
        ):
            raise ValueError(
                "provider base_url must not use an ambiguous numeric hostname"
            )
        local_target = bool(
            hostname == "localhost"
            or (address is not None and (address.is_loopback or address.is_private))
        )
        if provider_kind is ProviderKind.OPENAI_COMPATIBLE:
            # is_private also includes documentation/reserved networks. Permit
            # cleartext only on loopback, RFC1918 and IPv6 unique-local addresses.
            local_target = hostname == "localhost" or bool(
                address
                and (
                    address.is_loopback
                    or any(address in network for network in _PRIVATE_PROVIDER_NETWORKS)
                )
            )
        if parts.scheme == "http" and not local_target:
            raise ValueError("non-local provider endpoints must use HTTPS")
        if path in {"", "/"}:
            path = "/v1"
        elif provider_kind is ProviderKind.VLLM and path != "/v1":
            raise ValueError("vLLM base_url must end with /v1")
    elif provider_kind in {
        ProviderKind.OLLAMA,
        ProviderKind.LOCAL_OPENAI_COMPATIBLE,
    }:
        if hostname != "localhost" and not (address and address.is_loopback):
            label = (
                "Ollama"
                if provider_kind is ProviderKind.OLLAMA
                else "Local OpenAI-compatible"
            )
            raise ValueError(
                f"{label} base_url must use localhost or a loopback IP address"
            )
        if provider_kind is ProviderKind.OLLAMA and parts.path not in {"", "/"}:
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
    elif (
        provider_kind is ProviderKind.OPENAI_COMPATIBLE and hostname == "openrouter.ai"
    ):
        # Repair the common website-URL mistake shown by older generic profiles.
        # The API adapter appends /models and /chat/completions itself.
        if port not in {None, 443}:
            raise ValueError("OpenRouter profiles must use the standard HTTPS port")
        if path in {"", "/models", "/api/v1/models"}:
            path = "/api/v1"
        elif path != "/api/v1":
            raise ValueError("OpenRouter base_url must be https://openrouter.ai/api/v1")
    elif (
        provider_kind is ProviderKind.OPENAI_COMPATIBLE
        and hostname == "api.openai.com"
        and not path
    ):
        path = "/v1"
    return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))


def normalize_search_base_url(kind: SearchProfileKind | str, value: str | None) -> str:
    """Canonicalize a search endpoint without enabling credential exfiltration.

    Tavily keys may only be sent to Tavily's official HTTPS API, and DuckDuckGo
    is pinned to its public HTML endpoint (no override at all). SearXNG and
    Perplexica are self-hosted by definition, so loopback/private HTTP endpoints
    are the *expected* configuration — the same trust decision already made for
    SearXNG and local provider endpoints (Ollama/vLLM). SSRF exposure for those
    kinds stays bounded because the URL is set only by the authenticated local
    user through settings REST, no stored credential is ever attached to search
    requests, cloud metadata hosts and link-local/multicast/reserved addresses
    remain hard-blocked, and every response is size/time-bounded. Credential-
    bearing URLs, ambiguous numeric hosts, queries, and fragments are rejected
    for every kind.
    """

    search_kind = SearchProfileKind(kind)
    defaults = {
        SearchProfileKind.TAVILY: TAVILY_DEFAULT_BASE_URL,
        SearchProfileKind.SEARXNG: SEARXNG_DEFAULT_BASE_URL,
        SearchProfileKind.PERPLEXICA: PERPLEXICA_DEFAULT_BASE_URL,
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

    kind_label = (
        "Perplexica" if search_kind is SearchProfileKind.PERPLEXICA else "SearXNG"
    )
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
    if search_kind is SearchProfileKind.PERPLEXICA:
        for suffix in ("/api/search", "/search", "/api"):
            if path.endswith(suffix):
                path = path[: -len(suffix)].rstrip("/")
                break
    elif path.endswith("/search"):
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
    runtime: VllmRuntimeConfig | None = None
    enabled: bool = True
    archived: bool = False
    last_health: ProviderHealth = ProviderHealth.UNKNOWN
    last_error: str | None = Field(default=None, max_length=2_000)
    last_checked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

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
        if self.kind is ProviderKind.VLLM:
            object.__setattr__(self, "runtime", self.runtime or VllmRuntimeConfig())
        elif self.runtime is not None:
            raise ValueError("runtime configuration is only valid for vLLM profiles")
        if (
            self.kind
            in {
                ProviderKind.OLLAMA,
                ProviderKind.LOCAL_OPENAI_COMPATIBLE,
            }
            and self.secret_ref is not None
        ):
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
    runtime: VllmRuntimeConfig | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_active_kind(self) -> ProviderProfileCreate:
        if self.kind not in ACTIVE_PROVIDER_KINDS:
            raise ValueError("choose a supported provider type")
        object.__setattr__(
            self, "base_url", normalize_provider_base_url(self.kind, self.base_url)
        )
        if self.kind is ProviderKind.VLLM and self.runtime is None:
            object.__setattr__(self, "runtime", VllmRuntimeConfig())
        if self.kind is not ProviderKind.VLLM and self.runtime is not None:
            raise ValueError("runtime configuration is only valid for vLLM profiles")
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
    runtime: VllmRuntimeConfig | None = None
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
    runtime: VllmRuntimeConfig | None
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


def _default_search_sources() -> list[Literal["web", "academic", "discussions"]]:
    return ["web"]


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
    # Perplexica-only model overrides (no key material — Perplexica holds its
    # own provider credentials; these merely select which of its models to use).
    chat_provider: str | None = Field(default=None, max_length=200)
    chat_model: str | None = Field(default=None, max_length=200)
    embedding_provider: str | None = Field(default=None, max_length=200)
    embedding_model: str | None = Field(default=None, max_length=200)
    optimization_mode: Literal["speed", "balanced", "quality"] = "balanced"
    # Which corpora Perplexica searches. A Literal rather than a patterned str so
    # the OpenAPI schema carries the constraint through to the generated client,
    # the same reasoning as ResearchSettings.search_backend.
    sources: list[Literal["web", "academic", "discussions"]] = Field(
        default_factory=_default_search_sources, max_length=3
    )
    # Framing passed to Perplexica's own answering model. No key material; this
    # only shapes how it writes, which is what turns a search into an analysis.
    system_instructions: str | None = Field(default=None, max_length=4_000)
    enabled: bool = True
    last_health: SearchProfileHealth = SearchProfileHealth.UNKNOWN
    last_error: str | None = Field(default=None, max_length=2_000)
    last_checked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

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

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, value: list[str]) -> list[str]:
        # Order-preserving de-duplication: Perplexica would accept a repeated
        # source, but the UI would then show a checkbox list that disagrees with
        # what was saved.
        deduplicated = list(dict.fromkeys(value))
        if not deduplicated:
            raise ValueError("sources must name at least one corpus to search")
        return deduplicated

    @field_validator("system_instructions")
    @classmethod
    def normalize_system_instructions(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator(
        "chat_provider", "chat_model", "embedding_provider", "embedding_model"
    )
    @classmethod
    def validate_model_override(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", cleaned):
            raise ValueError("model overrides contain unsupported characters")
        return cleaned

    @model_validator(mode="after")
    def normalize_and_validate(self) -> SearchProfile:
        object.__setattr__(
            self, "base_url", normalize_search_base_url(self.kind, self.base_url)
        )
        if self.kind not in KEYED_SEARCH_KINDS and self.secret_ref is not None:
            raise ValueError(
                f"{self.kind.value} profiles do not accept API-key credentials"
            )
        if self.kind is not SearchProfileKind.PERPLEXICA and any(
            (
                self.chat_provider,
                self.chat_model,
                self.embedding_provider,
                self.embedding_model,
            )
        ):
            raise ValueError("model overrides are only valid on Perplexica profiles")
        return self


class SearchProfileCreate(StrictModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    kind: SearchProfileKind
    base_url: str | None = Field(default=None, max_length=2_048)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    max_results: int = Field(default=10, ge=1, le=100)
    timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    chat_provider: str | None = Field(default=None, max_length=200)
    chat_model: str | None = Field(default=None, max_length=200)
    embedding_provider: str | None = Field(default=None, max_length=200)
    embedding_model: str | None = Field(default=None, max_length=200)
    optimization_mode: Literal["speed", "balanced", "quality"] = "balanced"
    sources: list[Literal["web", "academic", "discussions"]] = Field(
        default_factory=_default_search_sources, max_length=3
    )
    system_instructions: str | None = Field(default=None, max_length=4_000)
    enabled: bool = True


class SearchProfileUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, max_length=2_048)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    clear_api_key: bool = False
    max_results: int | None = Field(default=None, ge=1, le=100)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=120.0)
    chat_provider: str | None = Field(default=None, max_length=200)
    chat_model: str | None = Field(default=None, max_length=200)
    embedding_provider: str | None = Field(default=None, max_length=200)
    embedding_model: str | None = Field(default=None, max_length=200)
    optimization_mode: Literal["speed", "balanced", "quality"] | None = None
    sources: list[Literal["web", "academic", "discussions"]] | None = Field(
        default=None, max_length=3
    )
    system_instructions: str | None = Field(default=None, max_length=4_000)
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
    chat_provider: str | None = None
    chat_model: str | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None
    optimization_mode: Literal["speed", "balanced", "quality"] = "balanced"
    sources: list[Literal["web", "academic", "discussions"]] = Field(
        default_factory=_default_search_sources, max_length=3
    )
    system_instructions: str | None = Field(default=None, max_length=4_000)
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
    #: Ask: edits and commands are approved one by one.
    SUPERVISED = "supervised"
    #: Plan: the agent reads and plans; nothing in the workspace changes.
    STRICT = "strict"
    #: Auto-edit: edits apply; commands and repository changes ask.
    AUTO_EDIT = "auto_edit"
    #: Full auto: everything except the built-in denylist runs (and, with an
    #: allowlist, anything not on it asks).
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
    if mode is WorkspacePermissionMode.STRICT:
        # Plan: read-only for the agent. Writes, deletes, commands and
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
            PermissionCapability.BROWSER_AUTOMATION,
            PermissionCapability.MCP_SERVERS,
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
            PermissionCapability.BROWSER_AUTOMATION,
            PermissionCapability.MCP_SERVERS,
            PermissionCapability.EXTERNAL_APIS,
        ):
            policy[capability] = PermissionDecision.ASK
        return policy
    for capability in PermissionCapability:
        policy[capability] = PermissionDecision.ALLOW
    # Full mode grants workspace autonomy, not implicit network exfiltration.
    for capability in (
        PermissionCapability.GIT_REMOTE,
        PermissionCapability.BROWSER_AUTOMATION,
        PermissionCapability.MCP_SERVERS,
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
        resolved = value.expanduser().resolve(strict=False)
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
        "disabled", "tavily", "searxng", "perplexica", "duckduckgo", "exa", "brave"
    ] = "disabled"
    searxng_base_url: str | None = None
    max_sources: int = Field(default=20, ge=1, le=200)
    fetch_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    # The built-in no-key DuckDuckGo fallback keeps research working when the
    # selected profile is down or nothing is configured yet.
    fallback_enabled: bool = True
    fallback_cooldown_seconds: float = Field(default=120.0, ge=10.0, le=3_600.0)
    # The orchestrated pipeline (ADR-030).
    default_preset: Literal["quick", "standard", "deep"] = "standard"
    #: Show the plan for approval before workers start (Standard and Deep).
    review_plan: bool = True
    #: Let the orchestrator ask up to three clarifying questions first.
    clarify: bool = True
    #: A cheaper provider profile for the parallel workers; None uses the
    #: conversation's model.
    worker_provider_id: str | None = Field(default=None, max_length=64)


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
    #: conversation; about 1,500 tokens per request.
    repo_map: bool = True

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
    #: `qdrant-client[fastembed]` already ships and FastEmbed runs its model on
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
    theme_family: Literal["flow", "aurora", "forest", "sand", "mono"] = "flow"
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


class ConversationSettings(StrictModel):
    """What one conversation overrides; anything left unset follows the defaults."""

    #: A model id from the conversation's provider; None keeps the profile default.
    model: str | None = Field(default=None, min_length=1, max_length=200)
    effort: ReasoningEffort | None = None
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
    code_graph: CodeGraphSettings = Field(default_factory=CodeGraphSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    memory: VectorMemorySettings = Field(default_factory=VectorMemorySettings)
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)
    desktop: DesktopSettings = Field(default_factory=DesktopSettings)
    chat: ChatSettings = Field(default_factory=ChatSettings)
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
    "ANTHROPIC_DEFAULT_BASE_URL",
    "DUCKDUCKGO_DEFAULT_BASE_URL",
    "OLLAMA_DEFAULT_BASE_URL",
    "OPENAI_DEFAULT_BASE_URL",
    "OPENROUTER_DEFAULT_BASE_URL",
    "PERPLEXICA_DEFAULT_BASE_URL",
    "QDRANT_DEFAULT_URL",
    "SEARXNG_DEFAULT_BASE_URL",
    "TAVILY_DEFAULT_BASE_URL",
    "VLLM_DEFAULT_BASE_URL",
    "ActiveProviderKind",
    "AgentLimits",
    "AppSettings",
    "AppearanceSettings",
    "CodeGraphSettings",
    "DesktopSettings",
    "ExecutionProfile",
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
    "VllmMode",
    "VllmRuntimeConfig",
    "WorkspacePermissionMode",
    "WorkspaceProfile",
    "WorkspaceProfileCreate",
    "WorkspaceProfileUpdate",
    "normalize_provider_base_url",
    "normalize_search_base_url",
    "permission_preset",
    "utc_now",
]
