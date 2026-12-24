"""The fake Edge every browser test drives (fake_page.py over fake_cdp.py)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from .fake_cdp import FakeCdp
from .fake_page import Rig, make_rig


@pytest_asyncio.fixture
async def rig(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Rig]:
    cdp = FakeCdp()
    ws_url = await cdp.start()
    # The folder downloads pass through is beside the profile.
    made = make_rig(
        cdp, ws_url, profile_dir=tmp_path_factory.mktemp("browser") / "profile"
    )
    try:
        yield made
    finally:
        await made.browser.aclose()
        await cdp.stop()
