"""Whether a model runs on this device: the one answer for what may be sent to it.

Kept to the server and the model in use, not the provider's name: Ollama also
runs models in its maker's cloud, through the same local address.
"""

from __future__ import annotations

import ipaddress
import json
import logging
from urllib.parse import urlsplit

import httpx

from ..settings.models import ProviderKind, ProviderProfile

_log = logging.getLogger(__name__)

#: How long the local server gets to say what a model is.
_ASK_TIMEOUT_S = 5.0
#: Far more than it says about any model.
_MAX_ANSWER_BYTES = 8 * 1024 * 1024


def is_loopback(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _named_for_the_cloud(model: str) -> bool:
    """Ollama's own names for its cloud models: ``glm-5:cloud``, ``x:480b-cloud``."""

    tag = model.rsplit(":", 1)[-1].strip().lower()
    return tag == "cloud" or tag.endswith("-cloud")


def set_up_on_this_device(profile: ProviderProfile) -> bool:
    """Whether a profile, as written, names a model in this computer's memory.

    For sizing a request, which happens before anything is asked of the server.
    What may be *sent* to a model is ``runs_on_this_device``'s to say.
    """

    return (
        profile.kind is ProviderKind.OLLAMA
        and is_loopback(profile.base_url or "")
        and not _named_for_the_cloud(profile.model)
    )


async def runs_on_this_device(profile: ProviderProfile | None) -> bool:
    """True only when it is certain that nothing sent to this model leaves here.

    Asked for each request that matters rather than remembered: a name can be
    given to another model at any time (``ollama cp``). Whatever cannot be told
    counts as the cloud.
    """

    if (
        profile is None
        or not profile.model.strip()
        or not set_up_on_this_device(profile)
    ):
        return False
    try:
        # trust_env=False as in OllamaClient: a proxy has no part in a request
        # that stays on this computer.
        async with (
            httpx.AsyncClient(timeout=_ASK_TIMEOUT_S, trust_env=False) as client,
            client.stream(
                "POST",
                f"{(profile.base_url or '').rstrip('/')}/api/show",
                json={"model": profile.model},
            ) as response,
        ):
            if response.status_code != 200:
                return False
            answer = bytearray()
            async for chunk in response.aiter_bytes():
                answer += chunk
                if len(answer) > _MAX_ANSWER_BYTES:
                    return False
        shown = json.loads(answer)
    except (httpx.HTTPError, ValueError, OSError):
        _log.info("Ollama did not say where %s runs", profile.model, exc_info=True)
        return False
    return (
        isinstance(shown, dict)
        and not shown.get("remote_host")
        and not shown.get("remote_model")
    )


__all__ = ["is_loopback", "runs_on_this_device", "set_up_on_this_device"]
