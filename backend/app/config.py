"""
Legacy/headless configuration loaded from the repository ``.env`` file.

The authenticated production API uses persisted provider, search, workspace,
and application profiles instead. These values remain for development harnesses
and compatibility routes; production runs never silently replace an unavailable
selected profile with a mock.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load a .env sitting at the repo root (one level above backend/) if present.
# Absence is fine; a headless caller must still explicitly select a usable path.
_REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_REPO_ROOT / ".env")


def _clean(value: str | None) -> str | None:
    """Treat empty/placeholder env values as unset."""
    if value is None:
        return None
    v = value.strip()
    return v or None


def _flag(value: str | None) -> bool:
    """Parse a boolean env var. Absent/empty is False."""
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value and value.strip() else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    tavily_api_key: str | None
    # Where sandboxed tools operate. Defaults to a workspace/ dir under the repo
    # root; created lazily by the selected headless sandbox.
    workspace_dir: Path
    # Where persistent state lives (SQLite file + vector index + audit log).
    # Defaulted so a partially-specified Config (tests, embedding uses) still builds.
    data_dir: Path = _REPO_ROOT / "data"
    llm_provider: str | None = None
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openrouter/free"
    vllm_api_key: str | None = None
    vllm_base_url: str = "http://127.0.0.1:8000/v1"
    vllm_model: str = ""
    llm_temperature: float = 0.2

    @property
    def has_tavily_key(self) -> bool:
        return self.tavily_api_key is not None

    @property
    def has_openrouter_key(self) -> bool:
        return self.openrouter_api_key is not None

    @property
    def db_path(self) -> Path:
        # STORAGE ANCHOR — do not rename to match the product. This filename
        # holds every persisted session, message, run, and research source.
        # See desktop/electron/main.cjs for the matching userData anchor.
        return self.data_dir / "code_chat.db"

    @property
    def audit_path(self) -> Path:
        return self.data_dir / "audit.log"

    @property
    def settings_db_path(self) -> Path:
        return self.data_dir / "settings.db"


def load_config() -> Config:
    workspace = _clean(os.getenv("WORKSPACE_DIR"))
    data = _clean(os.getenv("DATA_DIR"))
    return Config(
        tavily_api_key=_clean(os.getenv("TAVILY_API_KEY")),
        workspace_dir=Path(workspace) if workspace else _REPO_ROOT / "workspace",
        data_dir=Path(data) if data else _REPO_ROOT / "data",
        llm_provider=_clean(os.getenv("LLM_PROVIDER")),
        ollama_base_url=_clean(os.getenv("OLLAMA_BASE_URL"))
        or "http://127.0.0.1:11434",
        ollama_model=_clean(os.getenv("OLLAMA_MODEL")) or "",
        openrouter_api_key=_clean(os.getenv("OPENROUTER_API_KEY")),
        openrouter_base_url=(
            _clean(os.getenv("OPENROUTER_BASE_URL")) or "https://openrouter.ai/api/v1"
        ),
        openrouter_model=_clean(os.getenv("OPENROUTER_MODEL")) or "openrouter/free",
        vllm_api_key=_clean(os.getenv("VLLM_API_KEY")),
        vllm_base_url=_clean(os.getenv("VLLM_BASE_URL")) or "http://127.0.0.1:8000/v1",
        vllm_model=_clean(os.getenv("VLLM_MODEL")) or "",
        llm_temperature=_float(os.getenv("LLM_TEMPERATURE"), 0.2),
    )


# A module-level instance is convenient for simple call sites; tests that need
# to vary the environment call load_config() themselves.
config = load_config()
