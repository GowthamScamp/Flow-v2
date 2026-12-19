"""Which app owns a window: the facts the permission layer decides on (3.0).

In Work mode Flow clicks and types on the user's real desktop, so before every
action it has to know whose window it is about to touch. ``identify`` answers
with an ``AppIdentity``: the owning process, its executable, the app's
AppUserModelID when it has one, the window's title, and whether the process runs
with more rights than Flow.

The operating-system calls sit behind ``WindowInfo``, so everything that decides
is plain code that tests drive with a fake. ``Win32WindowInfo`` is the real one,
built on ctypes with explicit argument and result types, like
``app/sandbox/job.py``. Every handle it opens is closed before it returns.

Not knowing never makes an app look safer. When Windows will not say what a
process is or what rights it has (access denied), that is nearly always because
it runs with more rights than Flow: an administrator window, a protected system
process. Flow then treats it as elevated, which the blocklist refuses, and an
executable it cannot name is refused too.
"""

from __future__ import annotations

import ctypes
import functools
import sys
import uuid
from collections.abc import Callable, Iterable, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any, Protocol


class UnsupportedPlatform(RuntimeError):
    """Raised off Windows: there are no windows here for Flow to identify."""


class WindowGone(LookupError):
    """The window closed (or never existed), so there is no app to identify."""


#: Integrity levels are the last sub-authority of a token's mandatory label SID.
MEDIUM_INTEGRITY = 0x2000
HIGH_INTEGRITY = 0x3000
SYSTEM_INTEGRITY = 0x4000

#: Universal Windows apps draw inside a frame window owned by this process.
UWP_FRAME_HOST = "applicationframehost.exe"


def _exe_stem(name: str) -> str:
    """``"Notepad.EXE"`` -> ``"notepad"``: how app names are compared."""

    lowered = name.strip().lower()
    return lowered[:-4] if lowered.endswith(".exe") else lowered


@dataclass(frozen=True, slots=True)
class AppIdentity:
    """The app behind one window, as far as Windows would tell.

    ``exe_path`` is empty and ``exe_name`` is empty when the image path could
    not be read. ``exe_name`` is always lower-case. ``is_uwp`` is set for
    Universal Windows apps, whose frame belongs to ApplicationFrameHost.exe:
    the other fields then describe the app process inside the frame.
    """

    pid: int
    exe_path: str
    exe_name: str
    aumid: str | None
    window_title: str
    elevated: bool
    is_uwp: bool

    def __post_init__(self) -> None:
        # Every rule compares names case-insensitively; normalising here means a
        # caller building an identity by hand cannot slip past one.
        object.__setattr__(self, "exe_name", self.exe_name.lower())

    @property
    def label(self) -> str:
        """A short name for approval cards: the executable's name as installed."""

        stem = PureWindowsPath(self.exe_path).stem or _exe_stem(self.exe_name)
        return stem or "this app"

    def is_one_of(
        self, names: Iterable[str], aumid_prefixes: Iterable[str] = ()
    ) -> bool:
        """Whether this app is one of ``names`` or ``aumid_prefixes``.

        Names are executables, with or without ``.exe``, in any case; one ending
        in ``*`` matches every executable that starts with it (``"keeper*"``).
        AUMID prefixes match the start of the AppUserModelID, in any case, which
        is how packaged apps are recognised whatever their version suffix.
        """

        stem = _exe_stem(self.exe_name)
        if stem:
            for name in names:
                pattern = _exe_stem(name)
                if pattern.endswith("*"):
                    if stem.startswith(pattern[:-1]):
                        return True
                elif stem == pattern:
                    return True
        aumid = (self.aumid or "").lower()
        return bool(aumid) and any(
            aumid.startswith(prefix.lower()) for prefix in aumid_prefixes if prefix
        )


@dataclass(frozen=True, slots=True)
class TokenInfo:
    """What a process's access token says about its rights.

    ``integrity`` is the mandatory integrity level (``MEDIUM_INTEGRITY`` for a
    normal app, ``HIGH_INTEGRITY`` for one run as administrator);
    ``elevated`` is the token's elevation flag. Either is None when Windows
    would not say.
    """

    integrity: int | None
    elevated: bool | None


def outranks(target: TokenInfo | None, own: TokenInfo | None) -> bool:
    """Whether a process runs with more rights than Flow does.

    True when its integrity level is higher than Flow's, or its token is
    elevated while Flow's is not. A process whose token could not be read at
    all counts as higher: on Windows that refusal is what an elevated or
    protected process looks like from a normal one. If Flow cannot read its own
    token, it assumes the ordinary case, a medium-integrity, unelevated app,
    which can only make more windows count as elevated.
    """

    if target is None or (target.integrity is None and target.elevated is None):
        return True
    own_integrity = MEDIUM_INTEGRITY
    own_elevated = False
    if own is not None:
        if own.integrity is not None:
            own_integrity = own.integrity
        if own.elevated is not None:
            own_elevated = own.elevated
    if target.integrity is not None and target.integrity > own_integrity:
        return True
    return bool(target.elevated) and not own_elevated


class WindowInfo(Protocol):
    """The operating-system questions ``identify`` asks, so tests can answer."""

    def window_pid(self, hwnd: int) -> int | None:
        """The id of the process that owns a window; None when it is gone."""
        ...

    def image_path(self, pid: int) -> str | None:
        """A process's executable path; None when Windows will not say."""
        ...

    def token(self, pid: int) -> TokenInfo | None:
        """A process's integrity and elevation; None when access is denied."""
        ...

    def own_token(self) -> TokenInfo | None:
        """Flow's own integrity and elevation, to compare others against."""
        ...

    def window_aumid(self, hwnd: int) -> str | None:
        """The AppUserModelID a window carries, if any."""
        ...

    def window_title(self, hwnd: int) -> str:
        """A window's caption; empty when it has none."""
        ...

    def child_windows(self, hwnd: int) -> Sequence[tuple[int, int]]:
        """Every window inside this one, each with its owning process id."""
        ...


def identify(hwnd: int, info: WindowInfo | None = None) -> AppIdentity:
    """Name the app that owns a window, resolving UWP frames to the real app.

    A Universal Windows app's top-level window belongs to ApplicationFrameHost,
    which hosts every such app; the app itself owns a child window inside it.
    Flow follows that child so the verdict is about Calculator or Windows
    Security, never about the host. If the child cannot be found (the app is
    still starting, or minimised), the identity stays the host's, which the
    blocklist refuses as unknown.

    Raises ``WindowGone`` when the window no longer exists, and
    ``UnsupportedPlatform`` off Windows when no ``info`` is given.
    """

    if info is None:
        info = Win32WindowInfo()
    pid = info.window_pid(hwnd)
    if not pid:
        raise WindowGone(f"Window {hwnd:#x} no longer exists")
    title = info.window_title(hwnd)
    aumid = info.window_aumid(hwnd)
    path = info.image_path(pid)
    is_uwp = False
    if path is not None and PureWindowsPath(path).name.lower() == UWP_FRAME_HOST:
        is_uwp = True
        for child, child_pid in info.child_windows(hwnd):
            if child_pid and child_pid != pid:
                pid = child_pid
                path = info.image_path(child_pid)
                aumid = info.window_aumid(child) or aumid
                title = title or info.window_title(child)
                break
    exe_path = path or ""
    return AppIdentity(
        pid=pid,
        exe_path=exe_path,
        exe_name=PureWindowsPath(exe_path).name.lower() if exe_path else "",
        aumid=aumid or None,
        window_title=title,
        elevated=outranks(info.token(pid), info.own_token()),
        is_uwp=is_uwp,
    )


# --- The real Windows calls ------------------------------------------------

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_ELEVATION = 20
_TOKEN_INTEGRITY_LEVEL = 25
_VT_LPWSTR = 31
_COINIT_APARTMENTTHREADED = 0x2
_S_OK = 0
_S_FALSE = 1
_MAX_PATH_CHARS = 32768
_MAX_TITLE_CHARS = 1024
# IPropertyStore's methods, after IUnknown's QueryInterface, AddRef, Release.
_VTABLE_RELEASE = 2
_VTABLE_GET_VALUE = 5


class _Guid(ctypes.Structure):
    _fields_ = (
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    )


def _guid(text: str) -> _Guid:
    return _Guid.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PropertyKey(ctypes.Structure):
    _fields_ = (("fmtid", _Guid), ("pid", wintypes.DWORD))


class _PropVariant(ctypes.Structure):
    # The 8-byte header, then the value union. Only its first pointer is read
    # (a string, for VT_LPWSTR); the second pads the union to its real size, 16
    # bytes on 64-bit Windows, so PropVariantClear never writes past the end.
    _fields_ = (
        ("vt", wintypes.USHORT),
        ("reserved1", wintypes.WORD),
        ("reserved2", wintypes.WORD),
        ("reserved3", wintypes.WORD),
        ("pointer", ctypes.c_void_p),
        ("padding", ctypes.c_void_p),
    )


class _SidAndAttributes(ctypes.Structure):
    # TOKEN_MANDATORY_LABEL is a single SID_AND_ATTRIBUTES.
    _fields_ = (("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD))


class _TokenElevation(ctypes.Structure):
    _fields_ = (("TokenIsElevated", wintypes.DWORD),)


_IID_PROPERTY_STORE = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"
_FMTID_APP_USER_MODEL = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
_PID_APP_USER_MODEL_ID = 5


class _Api:
    """The DLL functions, typed once. Private ``WinDLL`` objects, so the
    argument types set here never clash with another module's."""

    # Declared here because ``__init__`` stops before assigning them on any
    # platform but Windows, so a type check for Linux or macOS sees no
    # assignment to infer them from (B-220).
    enum_proc: Callable[..., Any]
    get_value: Callable[..., Any]
    release: Callable[..., Any]
    iid_property_store: _Guid
    pkey_app_user_model_id: _PropertyKey

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise UnsupportedPlatform("Flow identifies windows on Windows only")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)

        user32.IsWindow.argtypes = (wintypes.HWND,)
        user32.IsWindow.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        )
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        # GetWindowTextW reads another process's caption without sending it a
        # message, so a hung app cannot hang Flow. (GetWindowTextLengthW is not
        # used: it may message the window.)
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetWindowTextW.restype = ctypes.c_int
        self.enum_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
        )
        user32.EnumChildWindows.argtypes = (
            wintypes.HWND,
            self.enum_proc,
            wintypes.LPARAM,
        )
        user32.EnumChildWindows.restype = wintypes.BOOL

        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        )
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.argtypes = ()
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL

        advapi32.OpenProcessToken.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        )
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        )
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetSidSubAuthorityCount.argtypes = (ctypes.c_void_p,)
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        advapi32.GetSidSubAuthority.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)

        shell32.SHGetPropertyStoreForWindow.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(_Guid),
            ctypes.POINTER(ctypes.c_void_p),
        )
        # A plain long rather than ctypes.HRESULT, which would raise on failure:
        # a window without a property store is ordinary, not an error.
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        ole32.CoInitializeEx.argtypes = (wintypes.LPVOID, wintypes.DWORD)
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = ()
        ole32.CoUninitialize.restype = None
        ole32.PropVariantClear.argtypes = (ctypes.POINTER(_PropVariant),)
        ole32.PropVariantClear.restype = ctypes.c_long

        # IPropertyStore::GetValue and IUnknown::Release, called through the
        # object's vtable.
        self.get_value = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )
        self.release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)

        self.user32: Any = user32
        self.kernel32: Any = kernel32
        self.advapi32: Any = advapi32
        self.shell32: Any = shell32
        self.ole32: Any = ole32
        self.iid_property_store = _guid(_IID_PROPERTY_STORE)
        self.pkey_app_user_model_id = _PropertyKey(
            _guid(_FMTID_APP_USER_MODEL), _PID_APP_USER_MODEL_ID
        )


@functools.cache
def _api() -> _Api:
    return _Api()


class Win32WindowInfo:
    """``WindowInfo`` answered by Windows itself.

    Reading only: nothing here opens, focuses, moves or sends input to a window.
    Raises ``UnsupportedPlatform`` when built off Windows.
    """

    def __init__(self) -> None:
        self._api = _api()

    def window_pid(self, hwnd: int) -> int | None:
        if not hwnd or not self._api.user32.IsWindow(hwnd):
            return None
        pid = wintypes.DWORD()
        if not self._api.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            return None
        return int(pid.value) or None

    def image_path(self, pid: int) -> str | None:
        kernel32 = self._api.kernel32
        process = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return None
        try:
            size = wintypes.DWORD(_MAX_PATH_CHARS)
            buffer = ctypes.create_unicode_buffer(_MAX_PATH_CHARS)
            if not kernel32.QueryFullProcessImageNameW(
                process, 0, buffer, ctypes.byref(size)
            ):
                return None
            return buffer.value or None
        finally:
            kernel32.CloseHandle(process)

    def token(self, pid: int) -> TokenInfo | None:
        kernel32 = self._api.kernel32
        process = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return None
        try:
            return self._token_of(process)
        finally:
            kernel32.CloseHandle(process)

    def own_token(self) -> TokenInfo | None:
        # The current-process pseudo-handle needs no closing.
        return self._token_of(self._api.kernel32.GetCurrentProcess())

    def window_aumid(self, hwnd: int) -> str | None:
        if not hwnd:
            return None
        ole32 = self._api.ole32
        # The property store is COM. A thread COM already runs on in another
        # mode answers RPC_E_CHANGED_MODE, and the store still works there; only
        # an initialisation this call made is undone.
        started = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        try:
            return self._read_aumid(hwnd)
        finally:
            if started in (_S_OK, _S_FALSE):
                ole32.CoUninitialize()

    def window_title(self, hwnd: int) -> str:
        if not hwnd:
            return ""
        buffer = ctypes.create_unicode_buffer(_MAX_TITLE_CHARS)
        copied = self._api.user32.GetWindowTextW(hwnd, buffer, _MAX_TITLE_CHARS)
        return buffer.value if copied > 0 else ""

    def child_windows(self, hwnd: int) -> Sequence[tuple[int, int]]:
        if not hwnd:
            return []
        found: list[int] = []

        def collect(child: int | None, _param: int) -> bool:
            if child:
                found.append(int(child))
            return True

        callback = self._api.enum_proc(collect)
        self._api.user32.EnumChildWindows(hwnd, callback, 0)
        return [(child, self.window_pid(child) or 0) for child in found]

    def _token_of(self, process: int) -> TokenInfo | None:
        api = self._api
        token = wintypes.HANDLE()
        if not api.advapi32.OpenProcessToken(
            process, _TOKEN_QUERY, ctypes.byref(token)
        ):
            return None
        try:
            return TokenInfo(
                integrity=self._integrity(token), elevated=self._elevated(token)
            )
        finally:
            api.kernel32.CloseHandle(token)

    def _integrity(self, token: wintypes.HANDLE) -> int | None:
        advapi32 = self._api.advapi32
        needed = wintypes.DWORD()
        # The first call only reports the size the label needs.
        advapi32.GetTokenInformation(
            token, _TOKEN_INTEGRITY_LEVEL, None, 0, ctypes.byref(needed)
        )
        if needed.value < ctypes.sizeof(_SidAndAttributes):
            return None
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(
            token, _TOKEN_INTEGRITY_LEVEL, buffer, needed, ctypes.byref(needed)
        ):
            return None
        sid = _SidAndAttributes.from_buffer(buffer).Sid
        if not sid:
            return None
        count = advapi32.GetSidSubAuthorityCount(sid)
        if not count or count[0] == 0:
            return None
        rid = advapi32.GetSidSubAuthority(sid, count[0] - 1)
        return int(rid[0]) if rid else None

    def _elevated(self, token: wintypes.HANDLE) -> bool | None:
        elevation = _TokenElevation()
        size = wintypes.DWORD()
        if not self._api.advapi32.GetTokenInformation(
            token,
            _TOKEN_ELEVATION,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(size),
        ):
            return None
        return bool(elevation.TokenIsElevated)

    def _read_aumid(self, hwnd: int) -> str | None:
        api = self._api
        store = ctypes.c_void_p()
        result = api.shell32.SHGetPropertyStoreForWindow(
            hwnd, ctypes.byref(api.iid_property_store), ctypes.byref(store)
        )
        if result < 0 or not store.value:
            return None
        vtable = ctypes.cast(
            store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        try:
            value = _PropVariant()
            get_value = api.get_value(vtable[_VTABLE_GET_VALUE])
            if get_value(store, ctypes.byref(api.pkey_app_user_model_id), value) < 0:
                return None
            try:
                if value.vt != _VT_LPWSTR or not value.pointer:
                    return None
                return ctypes.wstring_at(value.pointer) or None
            finally:
                api.ole32.PropVariantClear(ctypes.byref(value))
        finally:
            api.release(vtable[_VTABLE_RELEASE])(store)


__all__ = [
    "HIGH_INTEGRITY",
    "MEDIUM_INTEGRITY",
    "SYSTEM_INTEGRITY",
    "UWP_FRAME_HOST",
    "AppIdentity",
    "TokenInfo",
    "UnsupportedPlatform",
    "Win32WindowInfo",
    "WindowGone",
    "WindowInfo",
    "identify",
    "outranks",
]
