"""Every provider failure the backend can report must be actionable in the UI.

`providerHints.ts` carries the map of hints whose own comment explains why it
exists: "daemon not running", "model not pulled" and "key
rejected" used to arrive as prose the UI had to substring-match, so it matched
none of them and showed raw text for every failure. The mechanism was built and
the codes were then never wired to it.

The map listed `provider_auth_failed`, which no production path raises -- the
only occurrence in this repository is a mock inside `test_provider_test_flow`,
which constructs the error itself and so passes while the real code is
unreachable. Meanwhile the entire HTTP-status family the adapters actually emit
(`provider_authentication_failed`, `provider_rate_limited`,
`provider_payment_required`, `provider_endpoint_or_model_missing`,
`provider_http_error`) had no hint at all -- including the rate-limit case a
free-tier key lands in constantly.

This reads both sides from source, because that is the only way to catch a code
that is emitted but never handled: every unit test on either side of the seam
passes while the seam itself is broken.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
LLM = BACKEND / "app" / "llm"
FRONTEND = BACKEND.parent / "frontend" / "src"
PROVIDER_HINTS = FRONTEND / "lib" / "providerHints.ts"
#: The screens that show a failed connection test: Settings and first-run setup.
HINT_SCREENS = ("ProviderSettings.tsx", "Onboarding.tsx")

# Codes that genuinely cannot reach the connection-test surface, each with the
# reason it is exempt. Anything else must be actionable.
EXEMPT = {
    # `inspect_model` refuses non-Ollama profiles, but `test_provider` only ever
    # calls it for Ollama, so the user cannot provoke this from the test button.
    "model_inspection_unsupported",
}


def _emitted_codes() -> set[str]:
    """Every provider error code any adapter can attach to a raised error."""

    codes: set[str] = set()
    for path in sorted(LLM.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        codes.update(re.findall(r'code="([a-z_]+)"', source))
        # `_status_code` maps HTTP statuses to codes via bare returns.
        for block in re.findall(
            r"def _status_code\(.*?\n(?=\n\n|\Z)", source, re.DOTALL
        ):
            codes.update(re.findall(r'return "([a-z_]+)"', block))
    return codes


def _ui_hint_codes() -> set[str]:
    source = PROVIDER_HINTS.read_text(encoding="utf-8")
    block = re.search(
        r"const HINTS: Record<string, string> = \{(.*?)\n\};",
        source,
        re.DOTALL,
    )
    assert block is not None, "HINTS is gone from providerHints.ts"
    return set(re.findall(r"^\s{2}([a-z_]+):", block.group(1), re.MULTILINE))


needs_frontend = pytest.mark.skipif(
    not FRONTEND.exists(), reason="frontend sources not present"
)


@needs_frontend
def test_the_scan_finds_both_sides_so_this_is_not_vacuous():
    emitted = _emitted_codes()
    hints = _ui_hint_codes()
    # Anchors: if a refactor breaks either regex, fail here rather than passing
    # an empty set against an empty set.
    assert "ollama_unavailable" in emitted
    assert "provider_authentication_failed" in emitted
    assert len(emitted) >= 12, sorted(emitted)
    assert len(hints) >= 6, sorted(hints)


@needs_frontend
@pytest.mark.parametrize("screen", HINT_SCREENS)
def test_every_screen_that_tests_a_provider_shows_the_hint(screen: str):
    source = (FRONTEND / "components" / screen).read_text(encoding="utf-8")
    # First-run setup also says where it is shown (`providerHint(code, "setup")`).
    assert re.search(r"providerHint\(result\.code[,)]", source)


@needs_frontend
def test_every_reportable_provider_failure_has_a_remediation_hint():
    missing = sorted(_emitted_codes() - _ui_hint_codes() - EXEMPT)

    assert not missing, (
        "these provider errors reach the user with no hint on what to do: "
        + ", ".join(missing)
    )


@needs_frontend
def test_the_ui_hints_no_failure_can_produce():
    """A hint for a code nothing raises is dead text that hides a real gap."""

    dead = sorted(_ui_hint_codes() - _emitted_codes())

    assert not dead, (
        "providerHints.ts offers remediation for codes no adapter emits, so "
        "the real failure shows raw prose instead: " + ", ".join(dead)
    )
