"""The fake Edge every browser test drives (fake_page.py over fake_cdp.py)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio

from .fake_cdp import FakeCdp
from .fake_page import Rig, make_rig


@pytest_asyncio.fixture
async def rig() -> AsyncIterator[Rig]:
    cdp = FakeCdp()
    ws_url = await cdp.start()
    made = make_rig(cdp, ws_url)
    try:
        yield made
    finally:
        await made.browser.aclose()
        await cdp.stop()
