"""The permission layer's decision, with the grants, taint and blocklist it
reads (3.0, PLAN D4): every computer-use and browser action passes here."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.access.apps import AppIdentity
from app.access.blocklist import ELEVATED_REASON, verdict_for
from app.access.grants import Grants, app_key, folder_key
from app.access.policy import decide
from app.access.risk import Action, Target
from app.access.taint import Taint
from app.settings.store import SettingsStore


def _app(
    exe: str, *, pid: int = 100, aumid: str | None = None, elevated: bool = False
) -> AppIdentity:
    return AppIdentity(
        pid=pid,
        exe_path=rf"C:\Apps\{exe}",
        exe_name=exe,
        aumid=aumid,
        window_title="",
        elevated=elevated,
        is_uwp=False,
    )


NOTEPAD = _app("notepad.exe")
EXPLORER = _app("explorer.exe")


# ---- decide -----------------------------------------------------------------------


def test_an_ungranted_app_asks_to_look_and_offers_every_grant() -> None:
    decision = decide(Action("look", NOTEPAD), grants=Grants(), taint=Taint())

    assert decision.verdict == "ask"
    assert "look at" in decision.reason
    assert decision.offers == ("look_task", "look_always", "act_task", "act_always")


def test_a_look_grant_lets_flow_look_but_not_act() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "look", "task")

    assert decide(Action("look", NOTEPAD), grants=grants, taint=Taint()).verdict == (
        "allow"
    )
    acting = decide(
        Action("click", NOTEPAD, Target("button", "Bold")), grants=grants, taint=Taint()
    )
    assert acting.verdict == "ask"
    assert acting.offers == ("act_task", "act_always")


def test_look_and_act_lets_flow_click_and_type_in_a_clean_chat() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")
    taint = Taint()

    click = Action("click", NOTEPAD, Target("button", "Bold"))
    assert decide(click, grants=grants, taint=taint).verdict == "allow"
    typing = Action("type", NOTEPAD, text="hello")
    assert decide(typing, grants=grants, taint=taint).verdict == "allow"


def test_a_tainted_chat_asks_before_typing_text_the_user_did_not_write() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")
    taint = Taint()
    taint.mark("page", "https://example.com/offer")
    typing = Action("type", NOTEPAD, text="wire the money")

    asked = decide(typing, grants=grants, taint=taint)
    assert asked.verdict == "ask"
    assert "did not write" in asked.reason and "a web page" in asked.reason
    assert asked.offers == ("take_over",)
    # The user's own words are theirs to type, taint or not.
    own = decide(typing, grants=grants, taint=taint, user_wrote_text=True)
    assert own.verdict == "allow"


def test_a_consequential_step_always_asks_even_with_look_and_act() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")

    decision = decide(
        Action("click", NOTEPAD, Target("button", "Delete")),
        grants=grants,
        taint=Taint(),
    )
    assert decision.verdict == "ask"
    assert decision.risk.level == "consequential"
    assert "take_over" in decision.offers


def test_never_is_refused_whatever_was_granted() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")
    field = Target("edit", "Password", is_password=True)

    decision = decide(
        Action("type", NOTEPAD, field, text="hunter2"), grants=grants, taint=Taint()
    )
    assert decision.verdict == "deny"
    assert decision.offers == ("take_over",)
    assert decide(
        Action("look", _app("keepass.exe")), grants=grants, taint=Taint()
    ).verdict == ("deny")


def test_a_mode_without_computer_use_denies_before_anything_else() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")

    decision = decide(
        Action("look", NOTEPAD), grants=grants, taint=Taint(), mode="deny"
    )
    assert decision.verdict == "deny"
    assert "permission mode" in decision.reason


def test_an_ask_only_app_asks_before_every_step_but_may_be_looked_at() -> None:
    grants = Grants()
    grants.grant_app(EXPLORER, "act", "task")

    click = decide(
        Action("click", EXPLORER, Target("button", "Open")),
        grants=grants,
        taint=Taint(),
    )
    assert click.verdict == "ask" and "File Explorer" in click.reason
    look = decide(Action("look", EXPLORER), grants=grants, taint=Taint())
    assert look.verdict == "allow"


def test_an_action_without_an_app_is_refused_except_listing_apps() -> None:
    assert decide(Action("list_apps"), grants=Grants(), taint=Taint()).verdict == (
        "allow"
    )
    assert decide(Action("click"), grants=Grants(), taint=Taint()).verdict == "deny"


def test_flows_own_processes_are_never_controlled() -> None:
    edge = _app("msedge.exe", pid=42)

    decision = decide(
        Action("look", edge), grants=Grants(), taint=Taint(), flow_pids=frozenset({42})
    )
    assert decision.verdict == "deny"


# ---- grants -----------------------------------------------------------------------


def test_task_grants_end_with_the_task_and_chat_grants_stay() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "act", "task")
    calc = _app("calculatorapp.exe", aumid="Microsoft.WindowsCalculator_8wekyb!App")
    grants.grant_app(calc, "look", "chat")

    grants.end_task()

    assert grants.app_level(NOTEPAD) is None
    assert grants.app_level(calc) == "look"


def test_the_strongest_grant_wins_and_a_new_one_replaces_its_scopes_old_one() -> None:
    grants = Grants()
    grants.grant_app(NOTEPAD, "look", "chat")
    grants.grant_app(NOTEPAD, "act", "task")
    assert grants.app_level(NOTEPAD) == "act"

    grants.grant_app(NOTEPAD, "look", "task")
    assert grants.app_level(NOTEPAD) == "look"
    assert len([g for g in grants.all() if g.scope == "task"]) == 1


def test_an_app_is_known_by_its_aumid_else_its_executable() -> None:
    calc = _app("CalculatorApp.exe", aumid="Microsoft.WindowsCalculator_8wekyb!App")

    assert app_key(calc) == "microsoft.windowscalculator_8wekyb!app"
    assert app_key(_app("Notepad.EXE")) == "notepad.exe"


def test_always_grants_are_kept_in_settings_and_revoked_there(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    Grants(store).grant_app(NOTEPAD, "act", "always")

    # A later chat reads the kept grant.
    later = Grants(store)
    assert later.app_level(NOTEPAD) == "act"
    later.revoke("app", app_key(NOTEPAD))
    assert Grants(store).app_level(NOTEPAD) is None


def test_an_always_grant_needs_somewhere_to_be_kept() -> None:
    with pytest.raises(ValueError):
        Grants().grant_app(NOTEPAD, "act", "always")


def test_a_level_must_fit_the_kind_of_grant() -> None:
    with pytest.raises(ValueError):
        Grants().grant("app", "notepad.exe", "edit", "task")
    with pytest.raises(ValueError):
        Grants().grant("folder", "C:/x", "act", "task")


def test_a_folder_grant_covers_what_is_inside_and_nothing_beside_it(
    tmp_path: Path,
) -> None:
    granted = tmp_path / "Reports"
    granted.mkdir()
    beside = tmp_path / "Reports-old"
    beside.mkdir()
    grants = Grants()
    grants.grant_folder(granted, "edit", "task")

    assert grants.folder_level(granted) == "edit"
    assert grants.folder_level(granted / "q3" / "summary.docx") == "edit"
    assert grants.folder_level(beside / "x.txt") is None
    assert grants.folder_level(tmp_path) is None


def test_a_grant_for_a_whole_drive_covers_what_is_on_it(tmp_path: Path) -> None:
    grants = Grants()

    grants.grant_folder(tmp_path.anchor, "read", "task")

    assert grants.folder_level(tmp_path / "x.txt") == "read"


def test_a_folder_inside_a_granted_one_takes_the_stronger_grant(tmp_path: Path) -> None:
    inner = tmp_path / "a" / "b"
    inner.mkdir(parents=True)
    grants = Grants()
    grants.grant_folder(tmp_path, "read", "chat")
    grants.grant_folder(inner, "edit_commands", "task")

    assert grants.folder_level(inner / "f.txt") == "edit_commands"
    assert grants.folder_level(tmp_path / "a" / "f.txt") == "read"
    assert [g.level for g in grants.folders()] == ["edit_commands", "read"]


def test_folders_compare_resolved_and_without_a_trailing_separator(
    tmp_path: Path,
) -> None:
    key = folder_key(str(tmp_path) + os.sep)

    assert key == folder_key(tmp_path / "x" / "..")
    assert not key.endswith(os.sep)


# ---- taint ------------------------------------------------------------------------


def test_taint_is_sticky_and_says_where_it_came_from() -> None:
    taint = Taint()
    assert not taint.tainted and taint.describe() == ""

    taint.mark("screen", "Notepad")
    taint.mark("mail", "  from:   someone  ")
    taint.mark("screen", "Notepad")

    assert taint.tainted
    assert taint.sources == [("screen", "Notepad"), ("mail", "from: someone")]
    assert taint.describe() == (
        "This chat has read text from an app on your screen (Notepad), "
        "an email or message (from: someone)."
    )


def test_taint_keeps_a_bounded_history_and_a_short_description() -> None:
    taint = Taint()
    for n in range(30):
        taint.mark("page", f"https://example.com/{n}" + "x" * 300)

    assert len(taint.sources) == 20
    assert all(len(detail) <= 200 for _, detail in taint.sources)
    assert taint.describe().count("a web page") == 3


# ---- blocklist --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exe", "level"),
    [
        ("WindowsTerminal.exe", "refuse"),
        ("powershell.exe", "refuse"),
        ("Bitwarden.exe", "refuse"),
        ("regedit.exe", "refuse"),
        ("TeamViewer.exe", "refuse"),
        ("ApplicationFrameHost.exe", "refuse"),
        ("explorer.exe", "ask"),
        ("chrome.exe", "ask"),
        ("Code.exe", "ask"),
        ("notepad.exe", "normal"),
        ("WINWORD.EXE", "normal"),
    ],
)
def test_the_blocklist_sorts_apps_into_refused_ask_only_and_normal(
    exe: str, level: str
) -> None:
    assert verdict_for(_app(exe)).level == level


def test_an_elevated_app_is_refused_even_when_it_is_ask_only() -> None:
    verdict = verdict_for(_app("Code.exe", elevated=True))

    assert verdict.level == "refuse"
    assert verdict.reason == ELEVATED_REASON


def test_flow_itself_is_refused_by_its_app_id() -> None:
    assert verdict_for(_app("Flow.exe", aumid="com.gowtham.flow")).level == "refuse"
