"""The test suite must never be able to touch real user state.

`app.config` defaults `data_dir` to `<repo>/data` — the live session database,
settings database, and audit log — and resolves it once, at import. Every test
that needs storage is *supposed* to redirect it, but "supposed to" is not a
guarantee: a stray `data/pytest-safety-existing/` directory in the repository was
evidence that a test had already written into real user state.

`tests/conftest.py` now redirects `DATA_DIR`/`WORKSPACE_DIR` to a throwaway
directory before `app.config` is imported. These tests are the guard on that
guard — they fail if the redirect is removed, reordered after the first `app.*`
import, or silently stops applying.
"""

from pathlib import Path

from app import config as config_module

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def test_data_dir_is_not_the_repository_data_directory():
    assert not _is_inside(config_module.config.data_dir, _REPO_ROOT / "data")


def test_workspace_dir_is_not_the_repository_workspace_directory():
    assert not _is_inside(config_module.config.workspace_dir, _REPO_ROOT / "workspace")


def test_no_state_path_resolves_inside_the_repository():
    """The databases and the audit log are the ones that matter most."""
    for path in (
        config_module.config.db_path,
        config_module.config.settings_db_path,
        config_module.config.audit_path,
    ):
        assert not _is_inside(path, _REPO_ROOT), (
            f"{path} resolves inside the repository"
        )


def test_a_freshly_loaded_config_is_redirected_too():
    """Code that calls `load_config()` itself must land in the scratch directory."""
    reloaded = config_module.load_config()
    assert not _is_inside(reloaded.data_dir, _REPO_ROOT)
    assert not _is_inside(reloaded.workspace_dir, _REPO_ROOT)
