"""
Reusable scripted mock scenarios. These let the coding/research modes be
exercised end-to-end with **no API key** — the same fixed sequence a competent
model would produce, so the demo and the automated tests share one script.

A scenario is just a list of ``MockTurn`` fed to ``MockLLMClient``. It proves the
*pipeline* (prompt → tools → sandbox → verify → report), not the model's
reasoning; the real model drives the same loop when a key is present.
"""

from __future__ import annotations

import json

from ..agent.events import ToolCall
from .mock_client import MockTurn


def _call(cid: str, name: str, **args: object) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments=json.dumps(args))


def fix_bank_overdraft_scenario() -> list[MockTurn]:
    """Coding mode: explore → plan → edit → verify → report, fixing the sample
    `bank` repo's overdraft bug (see app/samples/fixture.py).

    Mirrors what the coding prompt asks for: read first, make one focused edit,
    run the tests to verify, then report.
    """
    _GUARD_NEW = (
        "        if amount > self.balance:\n"
        '            raise InsufficientFunds("cannot withdraw more than the balance")\n'
        "        self.balance -= amount"
    )
    _PLAN = [
        {"text": "Read bank.py and the test to find the bug"},
        {"text": "Add the insufficient-funds guard to withdraw"},
        {"text": "Run the tests to verify"},
    ]

    def _plan_at(active: int) -> list[dict[str, str]]:
        """The same three steps with everything before ``active`` marked done."""
        return [
            {
                "text": s["text"],
                "status": "done"
                if i < active
                else "active"
                if i == active
                else "pending",
            }
            for i, s in enumerate(_PLAN)
        ]

    return [
        # PLAN: publish the checklist before touching anything.
        MockTurn(
            text="Here's my plan.",
            tool_calls=[_call("p1", "plan", steps=_plan_at(0))],
        ),
        # EXPLORE: read the buggy file.
        MockTurn(
            text="Let me look at the account code.",
            tool_calls=[_call("c1", "read_file", file_path="bank.py")],
        ),
        # (optional) look at the test to understand the contract.
        MockTurn(tool_calls=[_call("c2", "read_file", file_path="run_tests.py")]),
        # EXECUTE: tick step 1 done, then add the funds check with an exact edit.
        MockTurn(
            text="The withdraw method never checks funds. I'll add the guard.",
            tool_calls=[
                _call("p2", "plan", steps=_plan_at(1)),
                _call(
                    "c3",
                    "edit_file",
                    file_path="bank.py",
                    old_string=(
                        "        # BUG: no funds check — this "
                        "lets the balance go negative.\n        "
                        "self.balance -= amount"
                    ),
                    new_string=_GUARD_NEW,
                ),
            ],
        ),
        # VERIFY: run the dependency-free test runner.
        MockTurn(
            tool_calls=[
                _call("p3", "plan", steps=_plan_at(2)),
                _call("c4", "run_tests", command="python run_tests.py"),
            ]
        ),
        # REPORT — every step done.
        MockTurn(
            tool_calls=[
                _call(
                    "p4",
                    "plan",
                    steps=[{"text": s["text"], "status": "done"} for s in _PLAN],
                )
            ]
        ),
        MockTurn(
            text=(
                "Fixed: `Account.withdraw` now raises `InsufficientFunds` when the "
                "amount exceeds the balance, leaving the "
                "balance unchanged. All tests pass."
            )
        ),
    ]


def fix_bank_with_failed_edit_then_recovery() -> list[MockTurn]:
    """The realistic real-model path: the first edit's ``old_string`` doesn't
    match the file (a common model slip), the tool returns an error, and the model
    recovers with a correct edit on the next round. Proves the loop feeds tool
    errors back usefully rather than giving up."""
    _GUARD_NEW = (
        "        if amount > self.balance:\n"
        '            raise InsufficientFunds("cannot withdraw more than the balance")\n'
        "        self.balance -= amount"
    )
    return [
        MockTurn(tool_calls=[_call("c1", "read_file", file_path="bank.py")]),
        # First attempt: old_string does NOT appear verbatim -> edit fails.
        MockTurn(
            tool_calls=[
                _call(
                    "c2",
                    "edit_file",
                    file_path="bank.py",
                    old_string="self.balance = self.balance - amount",  # wrong text
                    new_string="pass",
                )
            ]
        ),
        # Recovery: use the exact current text.
        MockTurn(
            text="That string wasn't present; using the exact line.",
            tool_calls=[
                _call(
                    "c3",
                    "edit_file",
                    file_path="bank.py",
                    old_string=(
                        "        # BUG: no funds check — this "
                        "lets the balance go negative.\n        "
                        "self.balance -= amount"
                    ),
                    new_string=_GUARD_NEW,
                )
            ],
        ),
        MockTurn(tool_calls=[_call("c4", "run_tests", command="python run_tests.py")]),
        MockTurn(
            text="Recovered from the mis-quoted edit and fixed the bug; tests pass."
        ),
    ]


# The two source URLs the mona-lisa corpus serves (see search/corpus.py).
_PAINTER_URL = "https://corpus.example/mona-lisa/painter"
_LOCATION_URL = "https://corpus.example/mona-lisa/location"


def research_mona_lisa_scenario() -> list[MockTurn]:
    """Research mode, full workflow: decompose → one search per sub-question →
    read each page in full → save_note with its source → synthesize → write a
    cited report. Paired with ``mona_lisa_corpus`` (search/corpus.py), the whole
    thing runs offline, exactly mirroring the research prompt's discipline.

    The final report cites every claim with an [n] that maps to the source list,
    which is what proves research mode end-to-end.
    """
    return [
        # DECOMPOSE + SEARCH (sub-question 1: who painted it).
        MockTurn(
            text=(
                "I'll break this into two sub-questions — who painted it, and where "
                "it's displayed — and research each."
            ),
            tool_calls=[_call("r1", "web_search", query="who painted the Mona Lisa")],
        ),
        # READ the top result in full.
        MockTurn(tool_calls=[_call("r2", "fetch_page", url=_PAINTER_URL)]),
        # NOTE the facts, each with its source.
        MockTurn(
            tool_calls=[
                _call(
                    "r3",
                    "save_note",
                    text=(
                        "The Mona Lisa was painted by Leonardo da Vinci (c. 1503-1519)."
                    ),
                    source=_PAINTER_URL,
                    excerpt="Art historians date the work to between 1503 and 1519.",
                ),
                _call(
                    "r4",
                    "save_note",
                    text="The sitter is generally identified as Lisa Gherardini.",
                    source=_PAINTER_URL,
                    excerpt="The sitter is generally identified as Lisa Gherardini",
                ),
            ]
        ),
        # SEARCH (sub-question 2: where it is).
        MockTurn(
            tool_calls=[
                _call("r5", "web_search", query="where is the Mona Lisa displayed")
            ]
        ),
        MockTurn(tool_calls=[_call("r6", "fetch_page", url=_LOCATION_URL)]),
        MockTurn(
            tool_calls=[
                _call(
                    "r7",
                    "save_note",
                    text=(
                        "The Mona Lisa is on permanent display "
                        "at the Louvre Museum in Paris, France."
                    ),
                    source=_LOCATION_URL,
                    excerpt=(
                        "The Mona Lisa is on permanent display "
                        "at the Louvre Museum in Paris"
                    ),
                ),
                _call(
                    "r8",
                    "save_note",
                    text="It is one of the most visited artworks in the world.",
                    source=_LOCATION_URL,
                    excerpt="It is among the most visited artworks in the world",
                ),
            ]
        ),
        # SYNTHESIZE.
        MockTurn(
            text=(
                "I have enough to write the report; let "
                "me assemble the cited scaffolding."
            ),
            tool_calls=[_call("r9", "synthesize")],
        ),
        # REPORT — inline [n] citations mapping to the source list.
        MockTurn(
            text=(
                "# Who painted the Mona Lisa, and where is it?\n\n"
                "The Mona Lisa was painted by the "
                "Italian Renaissance artist Leonardo da "
                "Vinci, "
                "with art historians dating the work to "
                "roughly 1503-1519 [1]. The sitter is "
                "generally identified as Lisa "
                "Gherardini, which is the origin of the "
                "painting's "
                "name [1].\n\n"
                "Today the painting is on permanent "
                "display at the Louvre Museum in Paris, "
                "France [2], where it is one of the most "
                "visited artworks in the world [2].\n\n"
                "## Sources\n"
                f"[1] {_PAINTER_URL}\n"
                f"[2] {_LOCATION_URL}"
            )
        ),
    ]
