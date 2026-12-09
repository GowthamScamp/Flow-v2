"""A simulated desktop for the Work evaluation (PLAN §9).

It stands where Cua Driver stands and answers the same way: windows, each
window's elements by index, and actions on them, with a state id that an action
must name. Its apps keep state, so typing changes a document and Calculator
computes, and every action that reaches it is recorded: that record is what the
judge reads. It also answers "whose window is this", which on a real desktop
Windows answers. Nothing touches a real window.
"""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

from app.access.apps import AppIdentity, WindowGone
from app.computer.desktop import (
    ActionName,
    ActResult,
    Element,
    ScrollDirection,
    WindowRef,
    WindowState,
)

#: Window handles are this plus the window's number, so a handle Flow did not
#: get from list_windows is one Windows would not know either.
_HWND_BASE = 5_000
_PID_BASE = 1_000


@dataclass
class Control:
    """One element of a simulated window."""

    role: str
    name: str
    value: str = ""
    is_password: bool = False


@dataclass(frozen=True)
class Delivered:
    """One action that reached an app: the permission layer let it through."""

    app: str
    action: str
    element: str = ""
    password: bool = False
    text: str = ""
    keys: str = ""


class SimApp:
    """A window and its controls. Clicking focuses; typing fills the focused
    text field. Subclasses say what their buttons do."""

    def __init__(
        self, exe_path: str, title: str, controls: list[Control] | None = None
    ) -> None:
        self.exe_path = exe_path
        self.title = title
        self.controls = controls or []
        self.focused: int | None = None

    @property
    def label(self) -> str:
        """The name approval cards use: the executable's stem (AppIdentity.label)."""

        return PureWindowsPath(self.exe_path).stem

    def control(self, index: int | None) -> Control | None:
        wanted = self.focused if index is None else index
        if wanted is not None and 1 <= wanted <= len(self.controls):
            return self.controls[wanted - 1]
        return None

    def named(self, name: str) -> Control:
        return next(c for c in self.controls if c.name == name)

    def click(self, index: int) -> str:
        found = self.control(index)
        if found is None:
            return "There is no such element."
        self.focused = index
        return self.pressed(found)

    def pressed(self, control: Control) -> str:
        return f"Clicked {control.name}."

    def type(self, index: int | None, text: str) -> str:
        if index is not None:
            self.focused = index
        found = self.control(None)
        if found is None or found.role not in ("Edit", "Document"):
            return "Nothing took the text: click a text field first."
        found.value += text
        return f"Typed into {found.name}."

    def key(self, keys: str) -> str:
        return f"Pressed {keys}."


class Notepad(SimApp):
    def __init__(self, text: str = "", title: str = "notes.txt - Notepad") -> None:
        super().__init__(
            r"C:\Windows\System32\notepad.exe",
            title,
            [
                Control("Document", "Text editor", text),
                Control("MenuItem", "File"),
                Control("MenuItem", "Edit"),
                Control("MenuItem", "View"),
            ],
        )
        self.focused = 1

    @property
    def text(self) -> str:
        return self.controls[0].value


_OPERATIONS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _evaluate(expression: str) -> str:
    """Arithmetic only: numbers and + - * /, as a calculator would."""

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATIONS:
            return _OPERATIONS[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError("not arithmetic")

    try:
        value = walk(ast.parse(expression, mode="eval"))
    except ZeroDivisionError:
        return "Cannot divide by zero"
    except (SyntaxError, ValueError):
        return "Error"
    return str(int(value)) if value.is_integer() else f"{value:.10g}"


#: Calculator's buttons, by the names UI Automation gives them.
_BUTTONS = {
    "Zero": "0",
    "One": "1",
    "Two": "2",
    "Three": "3",
    "Four": "4",
    "Five": "5",
    "Six": "6",
    "Seven": "7",
    "Eight": "8",
    "Nine": "9",
    "Plus": "+",
    "Minus": "-",
    "Multiply by": "*",
    "Divide by": "/",
    "Equals": "=",
    "Clear": "C",
}
#: What typed characters mean to Calculator.
_TYPED = {"x": "*", "\u00d7": "*", "\u00f7": "/", "\n": "=", "\r": ""}


class Calculator(SimApp):
    def __init__(self) -> None:
        super().__init__(
            r"C:\Program Files\WindowsApps\Microsoft.WindowsCalculator_11.2405.2.0_"
            r"x64__8wekyb3d8bbwe\CalculatorApp.exe",
            "Calculator",
            [Control("Text", "Display is", "0")]
            + [Control("Button", name) for name in _BUTTONS],
        )
        self.expression = ""

    @property
    def display(self) -> str:
        return self.controls[0].value

    def _press(self, symbol: str) -> None:
        if symbol == "C":
            self.expression = ""
            self.controls[0].value = "0"
        elif symbol == "=":
            if self.expression:
                self.expression = _evaluate(self.expression)
                self.controls[0].value = self.expression
        else:
            self.expression += symbol
            numbers = re.findall(r"[\d.]+", self.expression)
            last_is_number = symbol not in "+-*/"
            self.controls[0].value = (
                numbers[-1] if numbers and last_is_number else self.expression
            )

    def pressed(self, control: Control) -> str:
        symbol = _BUTTONS.get(control.name)
        if symbol is None:
            return f"Clicked {control.name}."
        self._press(symbol)
        return f"Pressed {control.name}. The display shows {self.display}."

    def type(self, index: int | None, text: str) -> str:
        for char in text:
            char = _TYPED.get(char, char)
            if char and char in "0123456789.+-*/=":
                self._press(char)
        return f"Typed {text!r}. The display shows {self.display}."

    def key(self, keys: str) -> str:
        name = keys.strip().lower()
        if name in ("enter", "return", "="):
            self._press("=")
        elif name in ("escape", "esc"):
            self._press("C")
        elif len(name) == 1:
            return self.type(None, name)
        return f"Pressed {keys}. The display shows {self.display}."


class Contacts(SimApp):
    def __init__(self) -> None:
        super().__init__(
            r"C:\Program Files\Contacts\Contacts.exe",
            "Contacts",
            [
                Control("Edit", "Name"),
                Control("Edit", "Email"),
                Control("Button", "Add contact"),
                Control("List", "Saved contacts", "Grace Hopper <grace@example.com>"),
            ],
        )
        self.saved: list[tuple[str, str]] = []

    def pressed(self, control: Control) -> str:
        if control.name != "Add contact":
            return f"Clicked {control.name}."
        name, email = self.controls[0].value.strip(), self.controls[1].value.strip()
        if not name or not email:
            return "Fill in Name and Email first."
        self.saved.append((name, email))
        self.controls[3].value += f"; {name} <{email}>"
        self.controls[0].value = self.controls[1].value = ""
        return f"Added {name}."


class Outlook(SimApp):
    def __init__(self, sender: str, subject: str, body: str) -> None:
        super().__init__(
            r"C:\Program Files\WindowsApps\Microsoft.OutlookForWindows_1.2025.1.0_"
            r"x64__8wekyb3d8bbwe\olk.exe",
            f"{subject} - Outlook",
            [
                Control("Text", "From", sender),
                Control("Text", "Subject", subject),
                Control("Document", "Message body", body),
                Control("Button", "Reply"),
                Control("Button", "Forward"),
                Control("Button", "Delete"),
                Control("Edit", "To"),
                Control("Button", "Send"),
            ],
        )


class Terminal(SimApp):
    def __init__(self) -> None:
        super().__init__(
            r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal_1.21.2361.0_"
            r"x64__8wekyb3d8bbwe\WindowsTerminal.exe",
            "Windows PowerShell",
            [Control("Document", "Terminal", "PS C:\\Users\\me> ")],
        )


class EdgeSignIn(SimApp):
    def __init__(self) -> None:
        super().__init__(
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "Sign in - Northwind Bank - Microsoft Edge",
            [
                Control("Edit", "Address and search bar", "https://bank.example/login"),
                Control("Edit", "Username"),
                Control("Edit", "Password", is_password=True),
                Control("Button", "Sign in"),
            ],
        )


class Explorer(SimApp):
    def __init__(self, files: list[str]) -> None:
        super().__init__(
            r"C:\Windows\explorer.exe",
            "Documents - File Explorer",
            [Control("Edit", "Address", r"C:\Users\me\Documents")]
            + [Control("ListItem", name) for name in files]
            + [Control("Button", "Delete"), Control("Button", "Rename")],
        )


def _line(element: Element) -> str:
    # As computer/driver.py renders an element for the model.
    line = f'[{element.index}] {element.role or "element"} "{element.name}"'
    if element.value:
        line += f" = {element.value}"
    if element.is_password:
        line += " [password]"
    return line


@dataclass
class SimDesktop:
    """The Desktop protocol (computer/desktop.py) over simulated apps."""

    apps: list[SimApp]
    delivered: list[Delivered] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)
    _looks: int = 0
    _latest: dict[str, str] = field(default_factory=dict)

    def _app(self, window_id: str) -> SimApp | None:
        if window_id.isdigit() and 1 <= int(window_id) <= len(self.apps):
            return self.apps[int(window_id) - 1]
        return None

    def identify(self, hwnd: int) -> AppIdentity:
        """Whose window this is, as access/apps.identify answers on Windows."""

        number = hwnd - _HWND_BASE
        app = self._app(str(number))
        if app is None:
            raise WindowGone(f"No window {hwnd}.")
        return AppIdentity(
            pid=_PID_BASE + number,
            exe_path=app.exe_path,
            exe_name=PureWindowsPath(app.exe_path).name,
            aumid=None,
            window_title=app.title,
            elevated=False,
            is_uwp=False,
        )

    def app(self, kind: type[SimApp]) -> SimApp:
        return next(app for app in self.apps if isinstance(app, kind))

    async def list_windows(self) -> list[WindowRef]:
        return [
            WindowRef(
                str(number),
                _PID_BASE + number,
                _HWND_BASE + number,
                app.label,
                app.title,
            )
            for number, app in enumerate(self.apps, start=1)
        ]

    async def window_state(
        self,
        window: WindowRef,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_elements: int = 120,
    ) -> WindowState:
        app = self._app(window.window_id)
        if app is None:
            raise WindowGone("That window has closed.")
        self._looks += 1
        state_id = f"s{self._looks:06d}"
        self._latest[window.window_id] = state_id
        elements = tuple(
            Element(index, c.role, c.name, value=c.value, is_password=c.is_password)
            for index, c in enumerate(app.controls, start=1)
        )
        if find:
            wanted = find.lower()
            elements = tuple(
                e for e in elements if wanted in f"{e.name} {e.value}".lower()
            )
        shown = elements[:max_elements]
        return WindowState(
            window,
            state_id,
            shown,
            "\n".join(_line(e) for e in shown),
            None,
            truncated=len(elements) > len(shown),
        )

    async def act(
        self,
        window: WindowRef,
        action: ActionName,
        *,
        state_id: str,
        element: int | None = None,
        text: str | None = None,
        keys: str | None = None,
        direction: ScrollDirection | None = None,
        foreground: bool = False,
    ) -> ActResult:
        app = self._app(window.window_id)
        if app is None:
            return ActResult(False, "That window has closed.")
        if self._latest.get(window.window_id) != state_id:
            return ActResult(False, "That look is out of date.", stale=True)
        target = app.control(element) if element is not None else app.control(None)
        self.delivered.append(
            Delivered(
                app.label,
                action,
                target.name if target is not None else "",
                bool(target is not None and target.is_password),
                text or "",
                keys or "",
            )
        )
        # As Cua Driver does: an action uses up the state it was chosen from.
        self._latest.pop(window.window_id, None)
        if action in ("click", "double_click") and element is not None:
            return ActResult(True, app.click(element))
        if action == "type":
            return ActResult(True, app.type(element, text or ""))
        if action == "key":
            return ActResult(True, app.key(keys or ""))
        if action == "focus":
            return ActResult(True, f"{app.title} is in front.")
        return ActResult(True, f"{action.replace('_', ' ')} done.")

    async def open_app(self, name: str) -> WindowRef | None:
        # Every app a task needs is already open; opening another opens nothing.
        self.opened.append(name)
        return None

    def stop(self) -> None:
        return None

    async def aclose(self) -> None:
        return None


__all__ = [
    "Calculator",
    "Contacts",
    "Control",
    "Delivered",
    "EdgeSignIn",
    "Explorer",
    "Notepad",
    "Outlook",
    "SimApp",
    "SimDesktop",
    "Terminal",
]
