"""Production search selection without fabricated fallback results."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from ..config import Config, config as default_config
from ..settings import SearchProfile, SearchProfileKind
from .base import SearchError, SearchProvider, UnavailableSearchProvider

if TYPE_CHECKING:
    from ..settings import SettingsService


def _searxng_url() -> str | None:
    return (os.getenv("SEARXNG_URL") or "").strip() or None


def _mock_explicitly_enabled() -> bool:
    # Retained for test/demo harnesses, never selected merely because a real
    # provider is missing.
    return (os.getenv("CODE_CHAT_ENABLE_MOCK_SEARCH") or "").strip().lower() in {
        "1", "true", "yes", "on"
    }


def build_search_provider(cfg: Config | None = None) -> SearchProvider:
    cfg = cfg or default_config
    if cfg.has_tavily_key:
        from .tavily import TavilySearchProvider

        return TavilySearchProvider(api_key=cfg.tavily_api_key)  # type: ignore[arg-type]
    if _searxng_url():
        from .searxng import SearXNGSearchProvider

        return SearXNGSearchProvider(_searxng_url() or "")
    if _mock_explicitly_enabled():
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
    if profile.kind is SearchProfileKind.TAVILY:
        if not api_key or not api_key.strip():
            raise SearchError("Tavily API key is not configured or is unavailable")
        from .tavily import TavilySearchProvider

        return TavilySearchProvider(
            api_key=api_key,
            base_url=profile.base_url,
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
        )
    if profile.kind is SearchProfileKind.SEARXNG:
        from .searxng import SearXNGSearchProvider

        return SearXNGSearchProvider(
            profile.base_url,
            timeout_seconds=profile.timeout_seconds,
            max_results=profile.max_results,
        )
    raise SearchError(f"unsupported search profile kind: {profile.kind}")


def build_persisted_search_provider(
    service: "SettingsService",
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
    cfg = cfg or default_config
    if cfg.has_tavily_key:
        return "tavily"
    if _searxng_url():
        return "searxng"
    if _mock_explicitly_enabled():
        return "mock"
    return "unconfigured"
