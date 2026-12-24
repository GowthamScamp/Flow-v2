"""Secrets longer than one Windows credential can hold.

The sign-in tokens of many MCP servers are: signing in worked, and then the
tokens could not be kept.
"""

from __future__ import annotations

import pytest

from app.settings import SecretStoreError, WindowsCredentialSecretStore


class CredentialManager:
    """Windows Credential Manager's rules, in memory."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.fail_after: int | None = None

    def write(self, target: str, _account: str, value: str) -> None:
        if len(value.encode("utf-16-le")) > 5 * 512:
            raise SecretStoreError("credential exceeds the size limit")
        if self.fail_after is not None:
            if self.fail_after == 0:
                raise SecretStoreError("the credential manager is locked")
            self.fail_after -= 1
        self.values[target] = value

    def read(self, target: str) -> str | None:
        return self.values.get(target)

    def delete(self, target: str) -> None:
        self.values.pop(target, None)


@pytest.fixture
def manager() -> CredentialManager:
    return CredentialManager()


@pytest.fixture
def store(manager) -> WindowsCredentialSecretStore:
    return WindowsCredentialSecretStore(service_name="TEST", api=manager)


@pytest.mark.parametrize(
    "secret",
    ["a" * 1_200, "b" * 1_201, "x" * 9_000, "schlüssel-🔑" * 400],
    ids=["one", "just-over", "tokens", "other-scripts"],
)
def test_a_secret_of_any_length_comes_back_whole(store, manager, secret):
    reference = store.put(secret)

    assert store.get(reference) == secret

    store.delete(reference)
    assert store.get(reference) is None
    assert manager.values == {}


def test_a_short_secret_is_stored_as_before(store, manager):
    reference = store.put("sk-short")

    assert manager.values == {f"TEST:{reference.removeprefix('keyring:')}": "sk-short"}


def test_replacing_a_long_secret_leaves_nothing_behind(store, manager):
    reference = store.put("x" * 9_000)

    assert store.put("y" * 5_000, reference=reference) == reference
    assert store.get(reference) == "y" * 5_000

    store.put("short", reference=reference)
    assert store.get(reference) == "short"
    assert len(manager.values) == 1


def test_a_replacement_that_fails_halfway_keeps_the_old_secret(store, manager):
    reference = store.put("x" * 9_000)
    manager.fail_after = 2

    with pytest.raises(SecretStoreError):
        store.put("y" * 9_000, reference=reference)

    assert store.get(reference) == "x" * 9_000


def test_a_missing_piece_is_a_missing_secret_not_half_of_one(store, manager):
    reference = store.put("x" * 9_000)
    manager.delete(next(name for name in manager.values if name.endswith(".1")))

    assert store.get(reference) is None


def test_a_secret_read_while_it_is_replaced_is_the_old_or_the_new_one(store, manager):
    reference = store.put("old " * 1_000)
    read = manager.read
    replaced = False

    def read_slowly(target: str) -> str | None:
        """The replacement lands between reading the name and the pieces."""

        nonlocal replaced
        value = read(target)
        if not replaced:
            replaced = True
            store.put("new " * 1_000, reference=reference)
        return value

    manager.read = read_slowly

    assert store.get(reference) in {("old " * 1_000).strip(), ("new " * 1_000).strip()}


def test_pieces_of_a_secret_that_could_not_be_kept_are_removed(store, manager):
    manager.fail_after = 2

    with pytest.raises(SecretStoreError):
        store.put("x" * 9_000)

    assert manager.values == {}
