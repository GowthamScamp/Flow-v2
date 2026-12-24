"""Configuration failures must be explicit, actionable and free of secrets."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import ENVIRONMENT_VARIABLES, Config, load_config
from app.llm.errors import ProviderConfigurationError
from app.llm.select import active_backend_name, build_llm_client


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LLM_TEMPERATURE", "not-a-number"),
        ("LLM_TEMPERATURE", "nan"),
        ("LLM_TEMPERATURE", "inf"),
        ("LLM_TEMPERATURE", "-0.1"),
        ("LLM_TEMPERATURE", "2.1"),
        ("LLM_PROVIDER", "mock"),
        # Retired providers (ADR-035) are refused by name, not ignored.
        ("LLM_PROVIDER", "vllm"),
        ("LLM_PROVIDER", "anthropic"),
        ("LLM_PROVIDER", "openai_compatible"),
        ("SANDBOX", "not-a-sandbox"),
        ("ALLOW_HOST_EXECUTION", "maybe"),
        ("FLOW_ALLOW_NO_AUTH", "maybe"),
        ("FLOW_ENABLE_DEMOS", "maybe"),
        ("FLOW_ENABLE_MOCK_SEARCH", "maybe"),
        ("FLOW_ALLOWED_ORIGINS", "*"),
        ("FLOW_ALLOWED_ORIGINS", "https://example.test/path"),
        ("FLOW_AUTH_TOKEN", "line\nbreak"),
        *[
            (name, "ftp://example.test")
            for name in (
                "OLLAMA_BASE_URL",
                "OPENROUTER_BASE_URL",
                "SEARXNG_URL",
                "QDRANT_URL",
            )
        ],
        *[
            (name, "maybe")
            for name in (
                "CODECHAT_RUN_LIVE_OPENROUTER",
                "CODECHAT_RUN_LIVE_OLLAMA",
                "CODECHAT_RUN_LIVE_TAVILY",
                "CODECHAT_RUN_LIVE_QDRANT",
            )
        ],
        ("QDRANT_COLLECTION_PREFIX", "unsafe/prefix"),
    ],
)
def test_invalid_environment_values_fail_with_variable_and_fix(
    monkeypatch, variable, value
):
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError, match=variable) as raised:
        load_config()
    assert "use" in str(raised.value).lower() or "set" in str(raised.value).lower()


def test_unconfigured_headless_provider_never_fabricates_an_answer():
    cfg = Config(tavily_api_key=None, workspace_dir=Path("."))
    assert active_backend_name(cfg) == "unconfigured"
    with pytest.raises(ProviderConfigurationError, match="provider"):
        build_llm_client(cfg)


def test_bad_endpoint_error_and_config_repr_hide_credentials(monkeypatch):
    secret = "fixture-sensitive-value"
    monkeypatch.setenv("OPENROUTER_BASE_URL", f"https://user:{secret}@example.test")
    with pytest.raises(ValueError, match="OPENROUTER_BASE_URL") as raised:
        load_config()
    assert secret not in str(raised.value)
    cfg = Config(
        tavily_api_key=secret, workspace_dir=Path("."), openrouter_api_key=secret
    )
    assert secret not in repr(cfg)


def test_server_rejects_bad_configuration_before_ready(tmp_path):
    environment = {
        **os.environ,
        "LLM_TEMPERATURE": "invalid",
        "DATA_DIR": str(tmp_path / "data"),
        "WORKSPACE_DIR": str(tmp_path / "workspace"),
    }
    result = subprocess.run(
        [sys.executable, "-m", "app.server", "--port", "0"],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        # Generous: a cold start on a busy computer is slow, and only a server
        # that wrongly keeps running would reach it.
        timeout=60,
    )
    assert result.returncode == 2
    assert "LLM_TEMPERATURE" in result.stderr
    assert "FLOW_READY" not in result.stdout


def test_template_covers_all_backend_configuration():
    template = Path(__file__).resolve().parents[2] / ".env.example"
    names = set(
        re.findall(
            r"^([A-Z][A-Z0-9_]*)=", template.read_text(encoding="utf-8"), re.MULTILINE
        )
    )
    assert names - {"VITE_WS_URL"} == ENVIRONMENT_VARIABLES
    load_config(
        dict(
            re.findall(
                r"^([A-Z][A-Z0-9_]*)=(.*)$",
                template.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
        )
    )


@pytest.mark.parametrize(
    "variable", ["WORKSPACE_DIR", "DATA_DIR", "FRONTEND_DIR", "FASTEMBED_CACHE_PATH"]
)
def test_existing_file_cannot_be_a_configured_directory(tmp_path, variable):
    path = tmp_path / "file.txt"
    path.write_text("data", encoding="utf-8")
    with pytest.raises(ValueError, match=variable):
        load_config({variable: str(path)})


def test_configured_frontend_must_have_a_built_entry(tmp_path):
    with pytest.raises(ValueError, match="FRONTEND_DIR"):
        load_config({"FRONTEND_DIR": str(tmp_path)})


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LOG_LEVEL", "warn"),
        ("LLM_PROVIDER", "openai"),
        ("QDRANT_URL", "localhost:6333"),
        ("SANDBOX", "yes"),
        ("OLLAMA_BASE_URL", "0.0.0.0"),
    ],
)
def test_the_installed_app_starts_whatever_other_programs_set(variable, value):
    """Such a variable is another program's; from source it is still refused."""
    with pytest.raises(ValueError, match=variable):
        load_config({variable: value})
    cfg = load_config({variable: value, "FLOW_INSTALLED": "1"})
    assert cfg == load_config({})


def test_the_installed_app_still_reads_what_is_meant_for_it(tmp_path):
    from app.audit import redact_sensitive

    key = "opaque-key-of-the-users-own-program"
    cfg = load_config(
        {
            "FLOW_INSTALLED": "1",
            "DATA_DIR": str(tmp_path),
            "FASTEMBED_CACHE_PATH": str(tmp_path / "models"),
            "FLOW_MANAGE_LOCAL_MODELS": "0",
            "TAVILY_API_KEY": key,
        }
    )
    assert cfg.data_dir == tmp_path
    assert cfg.fastembed_cache_path == tmp_path / "models"
    assert cfg.manage_local_models is False
    # Not used, and still kept out of logs: a command may print it.
    assert cfg.tavily_api_key is None
    assert key not in redact_sensitive(f"TAVILY_API_KEY is {key}")
    with pytest.raises(ValueError, match="FLOW_ENABLE_DEMOS"):
        load_config({"FLOW_INSTALLED": "1", "FLOW_ENABLE_DEMOS": "maybe"})


@pytest.mark.parametrize(
    ("provider", "missing"),
    [
        ("ollama", "OLLAMA_MODEL"),
        ("openrouter", "OPENROUTER_API_KEY"),
    ],
)
def test_explicit_headless_provider_requires_its_startup_inputs(provider, missing):
    with pytest.raises(ValueError, match=missing):
        load_config({"LLM_PROVIDER": provider})


@pytest.mark.parametrize(
    "variable",
    [
        "CODECHAT_RUN_LIVE_FASTEMBED",
        "CODECHAT_RUN_LIVE_OPENROUTER",
        "FLOW_ALLOW_NO_AUTH",
    ],
)
def test_live_and_no_auth_flags_require_literal_opt_in(variable):
    with pytest.raises(ValueError, match=variable):
        load_config({variable: "true"})


def test_config_is_typed_frozen_and_preserves_storage_names(tmp_path):
    from pydantic import ValidationError

    cfg = load_config(
        {"DATA_DIR": str(tmp_path / "data with spaces"), "ALLOW_HOST_EXECUTION": "TRUE"}
    )
    assert cfg.allow_host_execution is True
    assert cfg.db_path.name == "code_chat.db"
    assert cfg.settings_db_path.name == "settings.db"
    assert cfg.auth_token is None and cfg.allow_no_auth is False
    with pytest.raises(ValidationError, match="frozen"):
        cfg.data_dir = tmp_path


def test_unconfigured_socket_returns_an_actionable_error_without_ready(
    tmp_path, monkeypatch
):
    from starlette.testclient import TestClient

    import app.config as config_module
    from app import services
    from app.main import app

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module, "config", load_config())
    services.reset_services()
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/sessions", json={"mode": "skeleton"})
            assert created.status_code == 201
            with client.websocket_connect(
                f"/api/v2/ws?session_id={created.json()['id']}"
            ) as ws:
                event = ws.receive_json()
                assert event["type"] == "error"
                assert "provider" in event["payload"]["message"]
                assert "Settings" in event["payload"]["message"]
    finally:
        services.reset_services()
