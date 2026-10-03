"""Path jail and command policy — the two security gates, unit-tested."""

from __future__ import annotations

import pytest

from app.sandbox.jail import JailError, resolve_in_jail
from app.tools.code.policy import Verdict, evaluate_command


def test_jail_allows_paths_inside(tmp_path):
    (tmp_path / "sub").mkdir()
    p = resolve_in_jail(tmp_path, "sub/file.txt")
    assert str(p).startswith(str(tmp_path.resolve()))


def test_jail_refuses_parent_traversal(tmp_path):
    with pytest.raises(JailError):
        resolve_in_jail(tmp_path, "../secret")
    with pytest.raises(JailError):
        resolve_in_jail(tmp_path, "../../etc/passwd")


def test_jail_treats_absolute_as_relative(tmp_path):
    # An absolute-looking path is confined to the workspace, not honored as host.
    p = resolve_in_jail(tmp_path, "/etc/passwd")
    assert str(p).startswith(str(tmp_path.resolve()))
    assert p.name == "passwd"


@pytest.mark.parametrize(
    "cmd",
    ["rm -rf /", "rm -rf ~/", ":(){ :|:& };:", "mkfs.ext4 /dev/sda", "shutdown -h now"],
)
def test_policy_denies_catastrophic(cmd):
    assert evaluate_command(cmd).verdict == Verdict.DENY


@pytest.mark.parametrize(
    "cmd",
    [
        "rm file.txt",
        "git push origin main",
        "git reset --hard HEAD~1",
        "sudo apt install x",
        "mv a b",
    ],
)
def test_policy_flags_destructive(cmd):
    assert evaluate_command(cmd).verdict == Verdict.NEEDS_APPROVAL


@pytest.mark.parametrize(
    "cmd", ["ls -la", "python script.py", "cat README.md", "echo hi"]
)
def test_policy_allows_ordinary(cmd):
    assert evaluate_command(cmd).verdict == Verdict.ALLOW
