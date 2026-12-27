"""Create, rename, and delete inside a registered workspace.

The explorer could read and save files but had no way to add, rename, or remove
anything, so a project opened in Flow was only half manageable. These routes
close that, and every one of them writes to the user's real filesystem — so the
refusals below are the point of this file, not an afterthought:

* nothing may resolve outside the workspace root;
* the workspace root itself is not a deletable entry;
* symlinks are refused, because the tree never shows them and following one
  would act on something other than the row that was clicked;
* nothing overwrites an existing path.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.audit import reset_audit_log
from app.services import reset_services
from tests.links import directory_link

_TOKEN = "test-local-auth-token"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    reset_audit_log()
    with TestClient(app) as client:
        yield client
    reset_audit_log()
    reset_services()


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_TOKEN}"}


@pytest.fixture
def workspace(api_client, tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    response = api_client.post(
        "/api/v1/workspaces",
        headers=_headers(),
        json={"id": "project", "name": "Project", "path": str(root)},
    )
    assert response.status_code == 201, response.text
    return root


def _create(client: TestClient, **body):
    return client.post(
        "/api/v1/workspaces/project/entry", headers=_headers(), json=body
    )


def _rename(client: TestClient, **body):
    return client.post(
        "/api/v1/workspaces/project/entry/rename", headers=_headers(), json=body
    )


def _delete(client: TestClient, path: str):
    return client.request(
        "DELETE",
        "/api/v1/workspaces/project/entry",
        headers=_headers(),
        params={"path": path},
    )


def test_creates_a_file_and_a_directory(api_client, workspace):
    file_response = _create(api_client, path="src/added.py", kind="file")
    assert file_response.status_code == 201, file_response.text
    assert file_response.json()["path"] == "src/added.py"
    assert (workspace / "src" / "added.py").read_text(encoding="utf-8") == ""

    dir_response = _create(api_client, path="docs/guides", kind="directory")
    assert dir_response.status_code == 201, dir_response.text
    assert (workspace / "docs" / "guides").is_dir()


def test_create_never_overwrites_an_existing_file(api_client, workspace):
    response = _create(api_client, path="src/main.py", kind="file")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "entry_exists"
    # The point of the refusal: the original content survives.
    assert (workspace / "src" / "main.py").read_text(
        encoding="utf-8"
    ) == "print('hi')\n"


def test_a_rename_may_change_only_the_case(api_client, workspace):
    # On Windows both names are one path, and nothing happened (B-321).
    for old, new in (("src/main.py", "src/Main.py"), ("src", "Src")):
        response = _rename(api_client, path=old, new_path=new)

        assert response.status_code == 200, response.text
        assert response.json() == {"path": new, "previous_path": old, "renamed": True}
        parent = workspace / Path(new).parent
        assert Path(new).name in [entry.name for entry in parent.iterdir()]
    assert (workspace / "Src" / "Main.py").read_text(
        encoding="utf-8"
    ) == "print('hi')\n"
    same = _rename(api_client, path="Src/Main.py", new_path="Src/Main.py")
    assert same.json()["renamed"] is False


def test_renames_a_file(api_client, workspace):
    response = _rename(api_client, path="src/main.py", new_path="src/entry.py")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "path": "src/entry.py",
        "previous_path": "src/main.py",
        "renamed": True,
    }
    assert not (workspace / "src" / "main.py").exists()
    assert (workspace / "src" / "entry.py").read_text(
        encoding="utf-8"
    ) == "print('hi')\n"


def test_rename_never_overwrites_the_destination(api_client, workspace):
    (workspace / "src" / "other.py").write_text("keep me\n", encoding="utf-8")

    response = _rename(api_client, path="src/main.py", new_path="src/other.py")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "entry_exists"
    assert (workspace / "src" / "other.py").read_text(encoding="utf-8") == "keep me\n"
    assert (workspace / "src" / "main.py").exists()


def test_rename_reports_a_missing_source(api_client, workspace):
    response = _rename(api_client, path="src/absent.py", new_path="src/new.py")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "entry_not_found"


def test_deletes_a_file(api_client, workspace):
    response = _delete(api_client, "src/main.py")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "path": "src/main.py",
        "kind": "file",
        "removed": 1,
        "deleted": True,
    }
    assert not (workspace / "src" / "main.py").exists()


def test_deletes_a_directory_and_counts_what_went(api_client, workspace):
    (workspace / "src" / "nested").mkdir()
    (workspace / "src" / "nested" / "a.txt").write_text("a", encoding="utf-8")

    response = _delete(api_client, "src")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "directory"
    # src/ itself, main.py, nested/, nested/a.txt
    assert body["removed"] == 4
    assert not (workspace / "src").exists()


def test_deletes_a_directory_holding_read_only_entries(api_client, workspace):
    # B-209. Git writes its objects read-only, and Windows will not remove a
    # read-only file or folder, so deleting a folder that held a clone stopped
    # partway and answered that it could not be deleted.
    clone = workspace / "src" / "vendor"
    blob = clone / ".git" / "objects" / "ab" / "cdef01"
    blob.parent.mkdir(parents=True)
    blob.write_text("object", encoding="utf-8")
    (clone / "lib.py").write_text("x = 1\n", encoding="utf-8")
    blob.chmod(stat.S_IREAD)
    if os.name == "nt":
        # A folder can carry the read-only attribute too. (On POSIX the same mode
        # would make the folder unwritable, which is a real refusal.)
        blob.parent.chmod(stat.S_IREAD)

    response = _delete(api_client, "src")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "directory"
    # src/, main.py, vendor/, lib.py, .git/, objects/, ab/, cdef01
    assert body["removed"] == 8
    assert not (workspace / "src").exists()


def test_removing_a_tree_never_acts_through_a_link(tmp_path):
    # B-209's fix clears a read-only flag before removing an entry. A link in the
    # tree is removed as a link, and what it points at keeps its flag and content.
    from app.file_security import remove_tree

    outside = tmp_path / "outside"
    outside.mkdir()
    kept = outside / "kept.txt"
    kept.write_text("precious", encoding="utf-8")
    kept.chmod(stat.S_IREAD)
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "own.txt").write_text("mine", encoding="utf-8")
    (tree / "own.txt").chmod(stat.S_IREAD)
    directory_link(outside, tree / "alias")

    remove_tree(tree)

    assert not tree.exists()
    assert kept.read_text(encoding="utf-8") == "precious"
    assert not os.access(kept, os.W_OK)
    kept.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_delete_reports_a_missing_entry(api_client, workspace):
    response = _delete(api_client, "src/absent.py")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "entry_not_found"


@pytest.mark.parametrize("escape", ["../outside.txt", "src/../../outside.txt"])
def test_refuses_paths_that_escape_the_workspace(api_client, workspace, escape):
    outside = workspace.parent / "outside.txt"
    outside.write_text("do not touch", encoding="utf-8")

    assert _create(api_client, path=escape, kind="file").status_code == 422
    assert _delete(api_client, escape).status_code == 400
    assert _rename(api_client, path="src/main.py", new_path=escape).status_code == 422

    assert outside.read_text(encoding="utf-8") == "do not touch"
    assert (workspace / "src" / "main.py").exists()


def test_refuses_an_absolute_path_outside_the_workspace(
    api_client, workspace, tmp_path
):
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("do not touch", encoding="utf-8")

    # The schema refuses the absolute form outright rather than letting the jail
    # reinterpret it as workspace-relative and act on a different file.
    assert _create(api_client, path=str(outside), kind="file").status_code == 422
    assert outside.read_text(encoding="utf-8") == "do not touch"


def test_refuses_to_delete_the_workspace_root(api_client, workspace):
    for candidate in (".", "src/.."):
        response = _delete(api_client, candidate)
        assert response.status_code in {400, 422}, (candidate, response.text)

    assert workspace.is_dir()
    assert (workspace / "src" / "main.py").exists()


@pytest.mark.skipif(
    os.name == "nt" and not os.environ.get("FLOW_TEST_SYMLINKS"),
    reason="Creating a symlink on Windows needs Developer Mode or elevation.",
)
def test_refuses_to_act_through_a_symlink(api_client, workspace, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("do not touch", encoding="utf-8")
    (workspace / "link.txt").symlink_to(secret)

    response = _delete(api_client, "link.txt")

    assert response.status_code == 400
    assert response.json()["detail"]["code"] in {
        "path_is_symlink",
        "path_outside_workspace",
    }
    assert secret.read_text(encoding="utf-8") == "do not touch"


def test_symlink_refusal_branch_holds_without_creating_one(
    api_client, workspace, monkeypatch
):
    """The same refusal, reachable on a host that cannot create symlinks.

    Creating one on Windows needs Developer Mode or elevation, so the test above
    skips here. This drives the branch directly rather than leaving the rule
    unverified on the machine the release is built on.
    """
    from pathlib import Path as _Path

    from app import api_v1

    real_is_symlink = _Path.is_symlink
    target_name = "main.py"

    def fake_is_symlink(self):
        return self.name == target_name or real_is_symlink(self)

    monkeypatch.setattr(_Path, "is_symlink", fake_is_symlink)

    with pytest.raises(Exception) as caught:
        api_v1._explorer_target(workspace, "src/main.py")
    assert getattr(caught.value, "status_code", None) == 400
    assert caught.value.detail["code"] == "path_is_symlink"
    monkeypatch.undo()
    assert (workspace / "src" / "main.py").exists()


def test_a_linked_folder_is_not_listed_and_nothing_acts_through_it(
    api_client, workspace
):
    # B-067. To Python a Windows junction is not a symlink, so the tree listed
    # `alias` under the path of the folder it points at, and deleting the
    # `alias` row ran rmtree on that folder: the user's real files.
    (workspace / "orig").mkdir()
    (workspace / "orig" / "data.txt").write_text("precious", encoding="utf-8")
    directory_link(workspace / "orig", workspace / "alias")

    tree = api_client.get("/api/v1/workspaces/project/tree", headers=_headers())
    assert tree.status_code == 200, tree.text
    names = [entry["name"] for entry in tree.json()["entries"]]
    assert "orig" in names
    assert "alias" not in names

    for response in (
        _delete(api_client, "alias"),
        _delete(api_client, "alias/data.txt"),
        _rename(api_client, path="alias", new_path="renamed"),
        _create(api_client, path="alias/new.txt", kind="file"),
    ):
        assert response.status_code == 400, response.text
        assert response.json()["detail"]["code"] == "path_is_symlink"
    assert (workspace / "orig" / "data.txt").read_text(encoding="utf-8") == "precious"
    assert not (workspace / "orig" / "new.txt").exists()


def test_explorer_search_does_not_report_a_file_twice_through_a_link(
    api_client, workspace
):
    (workspace / "orig").mkdir()
    (workspace / "orig" / "data.txt").write_text("needle\n", encoding="utf-8")
    directory_link(workspace / "orig", workspace / "alias")

    response = api_client.get(
        "/api/v1/workspaces/project/search",
        headers=_headers(),
        params={"q": "needle"},
    )

    assert response.status_code == 200, response.text
    assert [match["path"] for match in response.json()["matches"]] == ["orig/data.txt"]


def test_entry_routes_require_the_launch_token(api_client, workspace):
    assert (
        api_client.post(
            "/api/v1/workspaces/project/entry", json={"path": "x.txt", "kind": "file"}
        ).status_code
        == 401
    )
    assert (
        api_client.request(
            "DELETE", "/api/v1/workspaces/project/entry", params={"path": "src/main.py"}
        ).status_code
        == 401
    )
    assert (workspace / "src" / "main.py").exists()


def test_writes_an_audit_record_for_every_change(api_client, workspace):
    import app.config as config_module

    _create(api_client, path="src/added.py", kind="file")
    _rename(api_client, path="src/added.py", new_path="src/renamed.py")
    _delete(api_client, "src/renamed.py")

    entries = api_client.get("/api/v1/audit?limit=100", headers=_headers()).json()[
        "entries"
    ]
    events = [entry.get("event") for entry in entries]
    assert "user_entry_create" in events
    assert "user_entry_rename" in events
    assert "user_entry_delete" in events
    assert config_module.config.audit_path.exists()
