"""Production search selection without fabricated fallback results."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..config import Config, load_config
from ..settings import SearchProfile, SearchProfileKind
from .base import SearchError, SearchProvider, UnavailableSearchProvider

if TYPE_CHECKING:
    from ..settings import SettingsService
    from ..settings.models import ResearchSettings


def build_search_provider(cfg: Config | None = None) -> SearchProvider:
    """Resolve a provider from the environment alone, with no fallback chain.

    Deliberately *not* wrapped with ``wrap_with_fallback``. Every product path
    reaches research through ``ws.py``, which passes an already-wrapped
    provider into ``build_research_loop``; this is only reached when that
    caller passes ``None``, which happens when the user has switched the
    fallback off. Wrapping here would reinstate the DuckDuckGo call they just
    declined, and would put an outbound request on a path that otherwise makes
    none.
    """

    cfg = cfg or load_config()
    if cfg.tavily_api_key:
        from .tavily import TavilySearchProvider

        return TavilySearchProvider(api_key=cfg.tavily_api_key)
    if cfg.searxng_url:
        from .searxng import SearXNGSearchProvider

        return SearXNGSearchProvider(cfg.searxng_url)
    if cfg.enable_mock_search:
        from .mock import MockSearchProvider

        return MockSearchProvider()
    return UnavailableSearchProvider()


def build_profile_search_provider(
    profile: SearchProfile,
    *,
    api_key: str | None = None,
    require_enabled: bool = True,
) -> SearchProvider:
    """Construct a real search adapter from a validated persisted profile.

    The caller resolves the opaque credential reference and supplies only the
    resulting Tavily key. No mock fallback is permitted for a configured
    profile, so configuration errors remain visible to the user.
    """

    if require_enabled and not profile.enabled:
        raise SearchError(f"search profile '{profile.id}' is disabled")
    if (
        profile.kind
        in {
            SearchProfileKind.TAVILY,
            SearchProfileKind.SEARXNG,
            SearchProfileKind.PERPLEXICA,
        }
        and not profile.base_url
    ):
        raise SearchError(f"search profile '{profile.id}' has no base URL")
    if profile.kind is SearchProfileKind.TAVILY:
        if not api_key or not api_key.strip():
            raise SearchError("Tavily API key is not configured or is unavailable")
        from .tavily import TavilySearchProvider

        return TavilySearchProvider(
            api_key=api_key,
            base_url=profile.base_url or "https://api.tavily.com",
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
        )
    if profile.kind is SearchProfileKind.SEARXNG:
        from .searxng import SearXNGSearchProvider

        return SearXNGSearchProvider(
            profile.base_url or "",
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
        )
    if profile.kind is SearchProfileKind.PERPLEXICA:
        from .perplexica import PerplexicaSearchProvider

        return PerplexicaSearchProvider(
            profile.base_url or "",
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
            chat_provider=profile.chat_provider,
            chat_model=profile.chat_model,
            embedding_provider=profile.embedding_provider,
            embedding_model=profile.embedding_model,
            optimization_mode=profile.optimization_mode,
            sources=list(profile.sources),
            system_instructions=profile.system_instructions,
        )
    if profile.kind in {SearchProfileKind.EXA, SearchProfileKind.BRAVE}:
        if not api_key or not api_key.strip():
            raise SearchError(
                f"{profile.kind.value.title()} API key is not configured "
                "or is unavailable"
            )
        if profile.kind is SearchProfileKind.EXA:
            from .exa import ExaSearchProvider

            return ExaSearchProvider(
                api_key,
                timeout_seconds=profile.timeout_seconds,
                max_results=profile.max_results,
            )
        from .brave import BraveSearchProvider

        return BraveSearchProvider(
            api_key,
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
        )
    if profile.kind is SearchProfileKind.DUCKDUCKGO:
        from .duckduckgo import DuckDuckGoSearchProvider

        return DuckDuckGoSearchProvider(
            timeout_seconds=profile.timeout_seconds,
            max_results=min(profile.max_results, 30),
        )
    raise SearchError(f"unsupported search profile kind: {profile.kind}")


def wrap_with_fallback(
    primary: SearchProvider | None,
    research: ResearchSettings | None = None,
) -> SearchProvider | None:
    """Chain the built-in no-key DuckDuckGo fallback behind the selected provider.

    This is what makes research work with zero configuration: no profile at all
    still yields a DuckDuckGo-backed provider. When the fallback is disabled in
    settings, the primary passes through unchanged (which may be ``None``).
    """

    fallback_enabled = research.fallback_enabled if research is not None else True
    cooldown = research.fallback_cooldown_seconds if research is not None else 120.0
    if not fallback_enabled:
        return primary
    from .duckduckgo import DuckDuckGoSearchProvider
    from .fallback import FallbackSearchProvider
    from .observed import unwrap_observed

    adapter = None if primary is None else unwrap_observed(primary)
    if primary is None or isinstance(adapter, UnavailableSearchProvider):
        return FallbackSearchProvider(
            [DuckDuckGoSearchProvider()], cooldown_seconds=cooldown
        )
    if isinstance(adapter, DuckDuckGoSearchProvider):
        return primary
    return FallbackSearchProvider(
        [primary, DuckDuckGoSearchProvider()], cooldown_seconds=cooldown
    )


def build_persisted_search_provider(
    service: SettingsService,
    profile_id: str | None = None,
) -> SearchProvider:
    """Resolve an explicit or selected profile and its credential from settings."""

    try:
        profile = (
            service.get_search_profile_record(profile_id)
            if profile_id is not None
            else service.get_selected_search_profile(require_enabled=True)
        )
    except Exception as exc:
        raise SearchError(f"could not load search profile: {exc}") from exc
    if profile is None:
        return UnavailableSearchProvider()
    try:
        api_key = service.resolve_search_secret(profile)
    except Exception as exc:
        raise SearchError("could not read the search profile credential") from exc
    return build_profile_search_provider(profile, api_key=api_key)


def active_search_name(cfg: Config | None = None) -> str:
    cfg = cfg or load_config()
    if cfg.has_tavily_key:
        return "tavily"
    if cfg.searxng_url:
        return "searxng"
    if cfg.enable_mock_search:
        return "mock"
    return "unconfigured"
