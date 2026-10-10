"""The product was renamed from "open Friday" to Flow; what existed before still works.

Storage identities (the data directory, the credential service, the database
files, the vector collection) never changed. What did change -- environment
variable names, the default theme family, the export format name -- still
accepts the old spelling, so an existing install, `.env` file or exported
conversation keeps working.
"""

from __future__ import annotations

from app.config import Config, load_config
from app.conversation_io import parse_import
from app.settings.models import AppearanceSettings, VectorMemorySettings


def test_old_environment_variable_names_are_still_honoured() -> None:
    config = load_config({"OPEN_FRIDAY_AUTH_TOKEN": "legacy-token"})
    assert config.auth_token == "legacy-token"


def test_the_new_name_wins_when_both_are_set() -> None:
    config = load_config(
        {"FLOW_AUTH_TOKEN": "current-token", "OPEN_FRIDAY_AUTH_TOKEN": "legacy-token"}
    )
    assert config.auth_token == "current-token"
    assert "FLOW_AUTH_TOKEN" in {
        field.alias for field in Config.model_fields.values() if field.alias
    }


def test_settings_saved_with_the_old_theme_family_still_load() -> None:
    assert AppearanceSettings.model_validate(
        {"theme_family": "friday"}
    ).theme_family == ("flow")
    assert AppearanceSettings().theme_family == "flow"


def test_the_library_keeps_its_collection_across_the_rename() -> None:
    # Renaming the default collection would hide every indexed document.
    assert VectorMemorySettings().collection_prefix == "open_friday_memory"


def test_conversations_exported_before_the_rename_import() -> None:
    parsed = parse_import(
        {
            "format": "open-friday/1",
            "exported_at": 1_700_000_000.0,
            "session": {"title": "Old export", "mode": "chat"},
            "active_leaf": 1,
            "messages": [
                {"seq": 0, "parent": None, "role": "user", "content": "Hi?"},
                {"seq": 1, "parent": 0, "role": "assistant", "content": "Hello."},
            ],
        }
    )
    assert parsed.session.title == "Old export"
    assert len(parsed.messages) == 2
