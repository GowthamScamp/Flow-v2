"""Credential storage that never persists plaintext in application SQLite.

Windows desktop builds use the native Credential Manager API. Non-Windows
headless builds may use the optional ``keyring`` extra, while development runs
can reference explicitly named environment variables. If no durable backend is
available, new values are held in process memory only and disappear at shutdown.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import re
import sys
import threading
import uuid
from typing import Protocol, runtime_checkable

from ..audit import register_secret

_log = logging.getLogger(__name__)

_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")

#: One Windows credential holds 1,280 characters. A longer secret (the sign-in
#: tokens of many MCP servers, a service account's key) is kept as several,
#: and the credential named by the reference says which.
_PIECE_CHARS = 1_200
_PIECES = re.compile(r"^flow-pieces:1:([0-9a-f]{32}):([1-9][0-9]{0,2})$")


class SecretStoreError(RuntimeError):
    pass


@runtime_checkable
class SecretStore(Protocol):
    @property
    def durable(self) -> bool:
        """Whether newly stored values survive process restart."""

    @property
    def backend_name(self) -> str:
        """Stable diagnostic name that never contains credential material."""

    def put(self, value: str, *, reference: str | None = None) -> str:
        """Store a secret and return an opaque reference."""

    def get(self, reference: str) -> str | None:
        """Resolve an opaque reference, or return ``None`` when unavailable."""

    def delete(self, reference: str) -> None:
        """Delete a stored secret. Missing references are harmless."""


class MemorySecretStore:
    """Thread-safe process-only fallback; intentionally not durable."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self._lock = threading.RLock()

    @property
    def durable(self) -> bool:
        return False

    @property
    def backend_name(self) -> str:
        return "process_memory"

    def put(self, value: str, *, reference: str | None = None) -> str:
        secret = _validate_secret(value)
        ref = (
            reference
            if reference and reference.startswith("memory:")
            else f"memory:{uuid.uuid4().hex}"
        )
        with self._lock:
            self._values[ref] = secret
        return ref

    def get(self, reference: str) -> str | None:
        if not reference.startswith("memory:"):
            return None
        with self._lock:
            return self._values.get(reference)

    def delete(self, reference: str) -> None:
        with self._lock:
            self._values.pop(reference, None)


class EnvironmentSecretStore:
    """Read-only resolver for explicit ``env:VARIABLE_NAME`` references."""

    @property
    def durable(self) -> bool:
        return False

    @property
    def backend_name(self) -> str:
        return "environment"

    @staticmethod
    def reference(variable_name: str) -> str:
        name = variable_name.strip()
        if name != name.upper() or not _ENV_NAME.fullmatch(name):
            raise ValueError("environment secret names must be uppercase identifiers")
        return f"env:{name}"

    def put(self, value: str, *, reference: str | None = None) -> str:
        raise SecretStoreError("environment-backed secrets are read-only")

    def get(self, reference: str) -> str | None:
        if not reference.startswith("env:"):
            return None
        name = reference[4:]
        if not _ENV_NAME.fullmatch(name):
            return None
        value = os.getenv(name)
        resolved = value.strip() if value and value.strip() else None
        register_secret(resolved)
        return resolved

    def delete(self, reference: str) -> None:
        # The application must never mutate the parent's environment.
        return None


class KeyringBackend(Protocol):
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def get_password(self, service: str, username: str) -> str | None: ...
    def delete_password(self, service: str, username: str) -> None: ...


class KeyringSecretStore:
    """OS credential-store adapter loaded lazily so keyring remains optional."""

    def __init__(
        self, *, service_name: str = "CODE_CHAT", backend: KeyringBackend | None = None
    ) -> None:
        # "CODE_CHAT" is a storage anchor — see CREDENTIAL_SERVICE_NAME below.
        if backend is None:
            try:
                import keyring
            except (
                ImportError
            ) as exc:  # pragma: no cover - platform/dependency specific
                raise SecretStoreError("the keyring package is not installed") from exc
            backend = keyring
        assert backend is not None
        self._backend: KeyringBackend = backend
        self._service_name = service_name

    @property
    def durable(self) -> bool:
        return True

    @property
    def backend_name(self) -> str:
        return "os_keyring"

    @classmethod
    def available(cls) -> bool:
        try:
            import keyring

            backend = keyring.get_keyring()
            return float(getattr(backend, "priority", 0) or 0) > 0
        except Exception:
            _log.debug("No usable OS keyring backend", exc_info=True)
            return False

    def put(self, value: str, *, reference: str | None = None) -> str:
        secret = _validate_secret(value)
        ref = (
            reference
            if reference and reference.startswith("keyring:")
            else f"keyring:{uuid.uuid4().hex}"
        )
        account = ref.removeprefix("keyring:")
        try:
            self._backend.set_password(self._service_name, account, secret)
        except (
            Exception
        ) as exc:  # pragma: no cover - depends on host credential manager
            raise SecretStoreError(
                f"could not store credential in the OS keyring: {exc}"
            ) from exc
        return ref

    def get(self, reference: str) -> str | None:
        if not reference.startswith("keyring:"):
            return None
        try:
            value = self._backend.get_password(
                self._service_name, reference.removeprefix("keyring:")
            )
            register_secret(value)
            return value
        except (
            Exception
        ) as exc:  # pragma: no cover - depends on host credential manager
            raise SecretStoreError(
                f"could not read credential from the OS keyring: {exc}"
            ) from exc

    def delete(self, reference: str) -> None:
        if not reference.startswith("keyring:"):
            return
        try:
            self._backend.delete_password(
                self._service_name, reference.removeprefix("keyring:")
            )
        except Exception as exc:
            if type(exc).__name__ != "PasswordDeleteError":
                raise SecretStoreError(
                    f"could not delete credential from the OS keyring: {exc}"
                ) from exc


class _WindowsCredentialApi:
    """Small ctypes wrapper around the Windows Credential Manager API.

    Keeping this adapter in the standard library makes the frozen desktop
    backend independent of Python keyring backend discovery. It is created only
    on Windows, so importing this module remains portable.
    """

    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2
    _ERROR_NOT_FOUND = 1168
    _MAX_BLOB_BYTES = 5 * 512

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )

        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        credential_pointer = ctypes.POINTER(Credential)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi32.CredWriteW.argtypes = [credential_pointer, wintypes.DWORD]
        advapi32.CredWriteW.restype = wintypes.BOOL
        advapi32.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(credential_pointer),
        ]
        advapi32.CredReadW.restype = wintypes.BOOL
        advapi32.CredDeleteW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        advapi32.CredDeleteW.restype = wintypes.BOOL
        advapi32.CredFree.argtypes = [ctypes.c_void_p]
        advapi32.CredFree.restype = None

        self._ctypes = ctypes
        self._credential_type = Credential
        self._credential_pointer = credential_pointer
        self._advapi32 = advapi32

    def write(self, target: str, account: str, value: str) -> None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )
        encoded = value.encode("utf-16-le")
        if len(encoded) > self._MAX_BLOB_BYTES:
            raise SecretStoreError(
                "credential exceeds the Windows Credential Manager size limit"
            )

        blob = (self._ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
        credential = self._credential_type()
        credential.Type = self._CRED_TYPE_GENERIC
        credential.TargetName = target
        credential.CredentialBlobSize = len(encoded)
        credential.CredentialBlob = self._ctypes.cast(
            blob, self._ctypes.POINTER(self._ctypes.c_ubyte)
        )
        credential.Persist = self._CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = account
        if not self._advapi32.CredWriteW(self._ctypes.byref(credential), 0):
            self._raise_last_error("write")

    def read(self, target: str) -> str | None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )
        pointer = self._credential_pointer()
        if not self._advapi32.CredReadW(
            target,
            self._CRED_TYPE_GENERIC,
            0,
            self._ctypes.byref(pointer),
        ):
            error_code = self._ctypes.get_last_error()
            if error_code == self._ERROR_NOT_FOUND:
                return None
            self._raise_error("read", error_code)

        try:
            size = int(pointer.contents.CredentialBlobSize)
            if size == 0:
                return ""
            raw = self._ctypes.string_at(pointer.contents.CredentialBlob, size)
            return raw.decode("utf-16-le")
        finally:
            self._advapi32.CredFree(pointer)

    def delete(self, target: str) -> None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )
        if self._advapi32.CredDeleteW(target, self._CRED_TYPE_GENERIC, 0):
            return
        error_code = self._ctypes.get_last_error()
        if error_code != self._ERROR_NOT_FOUND:
            self._raise_error("delete", error_code)

    def _raise_last_error(self, operation: str) -> None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )
        self._raise_error(operation, self._ctypes.get_last_error())

    def _raise_error(self, operation: str, error_code: int) -> None:
        if sys.platform != "win32":
            raise SecretStoreError(
                "Windows Credential Manager is only available on Windows"
            )
        error = self._ctypes.WinError(error_code)
        raise SecretStoreError(
            f"Windows Credential Manager could not {operation} the credential: {error}"
        ) from error


def _piece_accounts(account: str, kept: str | None) -> list[str]:
    """The accounts of a secret kept in pieces; none for a short one."""

    found = _PIECES.fullmatch(kept or "")
    if found is None:
        return []
    return [f"{account}.{found[1]}.{index}" for index in range(int(found[2]))]


class WindowsCredentialSecretStore:
    """Durable native Windows Credential Manager implementation.

    References deliberately retain the established ``keyring:`` prefix so
    provider/search database schemas and older application versions continue
    to treat them as opaque OS-credential references.
    """

    def __init__(
        self,
        *,
        # "CODE_CHAT" is a storage anchor — see CREDENTIAL_SERVICE_NAME below.
        service_name: str = "CODE_CHAT",
        api: _WindowsCredentialApi | None = None,
    ) -> None:
        normalized_service = service_name.strip()
        if not normalized_service or len(normalized_service) > 128:
            raise ValueError("service_name must contain between 1 and 128 characters")
        self._service_name = normalized_service
        self._api = api or _WindowsCredentialApi()

    @property
    def durable(self) -> bool:
        return True

    @property
    def backend_name(self) -> str:
        return "windows_credential_manager"

    @classmethod
    def available(cls) -> bool:
        if os.name != "nt":
            return False
        try:
            _WindowsCredentialApi()
            return True
        except Exception:
            _log.debug("Windows Credential Manager is unavailable", exc_info=True)
            return False

    def put(self, value: str, *, reference: str | None = None) -> str:
        secret = _validate_secret(value)
        ref = (
            reference
            if reference and reference.startswith("keyring:")
            else f"keyring:{uuid.uuid4().hex}"
        )
        account = ref.removeprefix("keyring:")
        try:
            previous = _piece_accounts(account, self._api.read(self._target(account)))
            self._write(account, secret)
            for piece in previous:
                self._api.delete(self._target(piece))
        except SecretStoreError:
            raise
        except Exception as exc:
            raise SecretStoreError(
                "could not store credential in Windows Credential Manager"
            ) from exc
        return ref

    def _write(self, account: str, secret: str) -> None:
        if len(secret.encode("utf-16-le")) <= 2 * _PIECE_CHARS and not (
            _PIECES.fullmatch(secret)
        ):
            self._api.write(self._target(account), account, secret)
            return
        # Base64, so a piece never begins or ends inside a character. The
        # pieces get names of their own and are written first: until the named
        # credential changes, the old secret is still whole.
        text = base64.b64encode(secret.encode("utf-8")).decode("ascii")
        pieces = [
            text[start : start + _PIECE_CHARS]
            for start in range(0, len(text), _PIECE_CHARS)
        ]
        batch = uuid.uuid4().hex
        written: list[str] = []
        try:
            for index, piece in enumerate(pieces):
                name = f"{account}.{batch}.{index}"
                self._api.write(self._target(name), name, piece)
                written.append(name)
            self._api.write(
                self._target(account), account, f"flow-pieces:1:{batch}:{len(pieces)}"
            )
        except Exception:
            # Nothing names these pieces, so nothing would ever delete them.
            for name in written:
                with contextlib.suppress(Exception):
                    self._api.delete(self._target(name))
            raise

    def _read(self, account: str) -> str | None:
        kept = self._api.read(self._target(account))
        while names := _piece_accounts(account, kept):
            pieces = [self._api.read(self._target(name)) for name in names]
            if all(piece is not None for piece in pieces):
                text = "".join(piece or "" for piece in pieces)
                return base64.b64decode(text).decode("utf-8")
            # Replaced while it was being read: the name says where the new
            # pieces are. The same name again means one is really missing.
            now = self._api.read(self._target(account))
            if now == kept:
                return None
            kept = now
        return kept

    def get(self, reference: str) -> str | None:
        if not reference.startswith("keyring:"):
            return None
        account = reference.removeprefix("keyring:")
        try:
            value = self._read(account)
            register_secret(value)
            return value
        except SecretStoreError:
            raise
        except Exception as exc:
            raise SecretStoreError(
                "could not read credential from Windows Credential Manager"
            ) from exc

    def delete(self, reference: str) -> None:
        if not reference.startswith("keyring:"):
            return
        account = reference.removeprefix("keyring:")
        try:
            pieces = _piece_accounts(account, self._api.read(self._target(account)))
            self._api.delete(self._target(account))
            for piece in pieces:
                self._api.delete(self._target(piece))
        except SecretStoreError:
            raise
        except Exception as exc:
            raise SecretStoreError(
                "could not delete credential from Windows Credential Manager"
            ) from exc

    def _target(self, account: str) -> str:
        return f"{self._service_name}:{account}"


class CompositeSecretStore:
    """Routes references and falls back to memory if the OS store cannot write."""

    def __init__(
        self,
        *,
        keyring_store: SecretStore | None = None,
        memory_store: MemorySecretStore | None = None,
        environment_store: EnvironmentSecretStore | None = None,
        fallback_on_durable_error: bool = True,
    ) -> None:
        self._keyring = keyring_store
        self._memory = memory_store or MemorySecretStore()
        self._environment = environment_store or EnvironmentSecretStore()
        self._fallback_on_durable_error = fallback_on_durable_error

    @property
    def durable(self) -> bool:
        return self._keyring is not None

    @property
    def backend_name(self) -> str:
        if isinstance(self._keyring, WindowsCredentialSecretStore):
            return "windows_credential_manager"
        if self._keyring is not None:
            return "os_keyring"
        return "process_memory"

    def put(self, value: str, *, reference: str | None = None) -> str:
        _validate_secret(value)
        if reference and reference.startswith("env:"):
            raise SecretStoreError("environment-backed secrets cannot be replaced")
        if self._keyring is not None:
            try:
                return self._keyring.put(value, reference=reference)
            except SecretStoreError:
                # A locked or unavailable credential manager must not cause the
                # secret to be written to disk. The process-only fallback is safe.
                if not self._fallback_on_durable_error:
                    raise
        memory_ref = (
            reference if reference and reference.startswith("memory:") else None
        )
        return self._memory.put(value, reference=memory_ref)

    def get(self, reference: str) -> str | None:
        if reference.startswith("env:"):
            return self._environment.get(reference)
        if reference.startswith("keyring:"):
            return self._keyring.get(reference) if self._keyring is not None else None
        if reference.startswith("memory:"):
            return self._memory.get(reference)
        return None

    def delete(self, reference: str) -> None:
        if reference.startswith("keyring:") and self._keyring is not None:
            self._keyring.delete(reference)
        elif reference.startswith("memory:"):
            self._memory.delete(reference)


#: STORAGE ANCHOR — do not rename to match the product.
#:
#: This is the service name every credential is filed under in Windows
#: Credential Manager / the OS keyring. Profiles store only an opaque
#: ``keyring:<uuid>`` reference, so changing this string makes every saved API
#: key unreadable with no way to recover it — the user would have to re-enter
#: them all. It intentionally outlives the code-chat -> Orion -> Flow
#: renames, exactly like the userData directory in desktop/electron/main.cjs.
CREDENTIAL_SERVICE_NAME = "CODE_CHAT"


def build_secret_store(
    *, service_name: str = CREDENTIAL_SERVICE_NAME
) -> CompositeSecretStore:
    if os.name == "nt":
        # Desktop credentials must either persist durably or fail visibly. A
        # successful-looking save that becomes a memory reference is unsafe and
        # surprising in production.
        windows_store = WindowsCredentialSecretStore(service_name=service_name)
        return CompositeSecretStore(
            keyring_store=windows_store,
            fallback_on_durable_error=False,
        )

    keyring_store = (
        KeyringSecretStore(service_name=service_name)
        if KeyringSecretStore.available()
        else None
    )
    return CompositeSecretStore(keyring_store=keyring_store)


def _validate_secret(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("secret value must not be empty")
    if len(value) > 16_384:
        raise ValueError("secret value is too large")
    secret = value.strip()
    register_secret(secret)
    return secret


__all__ = [
    "CompositeSecretStore",
    "EnvironmentSecretStore",
    "KeyringSecretStore",
    "MemorySecretStore",
    "SecretStore",
    "SecretStoreError",
    "WindowsCredentialSecretStore",
    "build_secret_store",
]
