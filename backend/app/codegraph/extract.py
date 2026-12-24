"""One source file → its outline: symbols, imports, calls and inheritance.

Parsing is tree-sitter (C, fast); the walk over the syntax tree is a single
pass with a small table per language. No model, no network, no tokens.
Languages without a grammar here still get a file node and line count.

An import records the names it brings into the file (``from a import b as c``
binds ``c`` to ``a``'s ``b``), and a call records what it was reached through
(``services`` in ``services.search()``). The index uses both to tell which
``search`` a call means, instead of guessing from the bare name.
"""

from __future__ import annotations

import functools
import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from tree_sitter import Language, Node, Parser

#: Files larger than this are indexed as a file node only.
MAX_PARSE_BYTES = 1_500_000
#: Lines kept per relationship: enough to show where it happens, bounded.
MAX_REFERENCE_LINES = 20
#: Definitions and calls nested deeper than this are not read. Each level costs a
#: few Python frames, and running out of them ended the whole workspace's index.
_MAX_NESTING = 150
#: A callee longer than this (a call on a whole wrapped script, a chain of
#: hundreds) is named by its last part alone: reading it all, at every level of
#: the chain, took minutes for one generated file.
_MAX_CALLEE_BYTES = 2_000
_SIGNATURE_CHARS = 240
_DOC_CHARS = 400

LANGUAGE_BY_EXTENSION: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".rs": "rust",
    ".go": "go",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
}


def language_of(path: str) -> str | None:
    return LANGUAGE_BY_EXTENSION.get(PurePosixPath(path).suffix.lower())


_GRAMMAR_MODULES = {
    "python": "tree_sitter_python",
    "javascript": "tree_sitter_javascript",
    "rust": "tree_sitter_rust",
    "go": "tree_sitter_go",
    "java": "tree_sitter_java",
    "c": "tree_sitter_c",
    "cpp": "tree_sitter_cpp",
}


@functools.cache
def _grammar(language: str) -> Language:
    if language in {"typescript", "tsx"}:
        typescript = importlib.import_module("tree_sitter_typescript")
        loader = (
            typescript.language_tsx
            if language == "tsx"
            else typescript.language_typescript
        )
        return Language(loader())
    module = importlib.import_module(_GRAMMAR_MODULES[language])
    return Language(module.language())


@dataclass
class Symbol:
    kind: str  # class | interface | type | function | method | constant
    name: str
    qualname: str
    start_line: int
    end_line: int
    signature: str = ""
    doc: str = ""
    exported: bool = False


@dataclass(frozen=True)
class Binding:
    """A name an import makes available in the importing file."""

    #: What the importing file calls it (``np`` in ``import numpy as np``).
    local: str
    #: The imported name. ``""`` binds the module itself, ``"*"`` is a
    #: wildcard and ``"default"`` a JavaScript default import.
    name: str


@dataclass
class Reference:
    kind: str  # import | call | extends | implements
    target: str
    #: Qualified name of the enclosing symbol ("" for file level).
    source: str
    line: int
    #: Imports only: the names the statement binds.
    names: list[Binding] = field(default_factory=list)
    #: Calls and bases only: what the name was reached through, dotted
    #: (``a.b`` for ``a.b.c()``); empty for a bare name.
    receiver: str = ""
    #: Every line the relationship appears on (the first MAX_REFERENCE_LINES).
    lines: list[int] = field(default_factory=list)


@dataclass
class FileOutline:
    path: str
    language: str | None
    loc: int
    symbols: list[Symbol] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)


def _text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def _first_line(node: Node) -> str:
    text = _text(node)
    line = text.split("\n", 1)[0].strip()
    return line[:_SIGNATURE_CHARS]


def _clean_string(raw: str) -> str:
    # The prefix first: with it in front, ``r"""..."""`` kept its quotes.
    stripped = re.sub(r"^[rbufRBUF]+(?=[\"'])", "", raw.strip())
    for quote in ('"""', "'''", '"', "'", "`"):
        if (
            stripped.startswith(quote)
            and stripped.endswith(quote)
            and len(stripped) >= 2 * len(quote)
        ):
            stripped = stripped[len(quote) : -len(quote)]
            break
    return " ".join(stripped.split())[:_DOC_CHARS]


def _without_arguments(text: str) -> str:
    """``text`` with type arguments and argument lists dropped, innermost first,
    so a chained call keeps its tail: ``App().start`` → ``App.start``."""

    cleaned = re.sub(r"<[^<>]*>", "", text)
    previous = None
    while previous != cleaned:
        previous = cleaned
        cleaned = re.sub(r"\([^()]*\)", "", cleaned)
    return cleaned


def _last_name(text: str) -> str:
    """The callee's own name: ``a.b.c()`` → ``c``; ``ns::f`` → ``f``;
    ``App().start`` → ``start``."""

    cleaned = _without_arguments(text).split("(", 1)[0]
    parts = re.split(r"\.|::|->", cleaned)
    return parts[-1].strip() if parts else ""


_DOTTED = re.compile(r"^[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*$")


def _receiver(text: str) -> str:
    """What a callee written ``text`` is reached through: ``a.b`` for ``a.b.c``,
    ``App`` for ``App().start``, ``ns`` for ``ns::f``.

    Anything that is not a plain dotted name once calls and type arguments are
    dropped (an index, a literal) gives "", and the call is resolved by its name
    alone.
    """

    cleaned = re.sub(r"\s+", "", _without_arguments(text))
    cleaned = cleaned.replace("?.", ".").replace("::", ".").replace("->", ".")
    head, separator, _tail = cleaned.rpartition(".")
    if not separator or not _DOTTED.match(head):
        return ""
    return head[:200]


class _Walker:
    def __init__(self, language: str, outline: FileOutline) -> None:
        self.language = language
        self.outline = outline
        self.scope: list[str] = []
        #: The kind of symbol each ``nested`` scope belongs to.
        self.kinds: list[str] = []
        self._handlers = _HANDLERS.get(language, {})
        self._depth = 0

    def qual(self, name: str) -> str:
        return ".".join([*self.scope, name])

    def add_symbol(
        self,
        node: Node,
        kind: str,
        name: str,
        *,
        doc: str = "",
        exported: bool = False,
        signature_node: Node | None = None,
    ) -> str:
        qualname = self.qual(name)
        self.outline.symbols.append(
            Symbol(
                kind=kind,
                name=name,
                qualname=qualname,
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                signature=_first_line(signature_node or node),
                doc=doc,
                exported=exported,
            )
        )
        return qualname

    def ref(
        self,
        kind: str,
        target: str,
        node: Node,
        *,
        names: list[Binding] | None = None,
        receiver: str = "",
    ) -> None:
        target = target.strip()
        if target:
            line = node.start_point[0] + 1
            self.outline.references.append(
                Reference(
                    kind,
                    target[:300],
                    ".".join(self.scope),
                    line,
                    names=list(names or []),
                    receiver=receiver,
                    lines=[line],
                )
            )

    def children(self, node: Node) -> None:
        """Handle everything of interest under ``node``, in source order.

        Only what has a handler recurses: a list of a thousand strings joined
        with ``+`` is a tree a thousand levels deep, with nothing in it to read.
        """

        waiting = list(reversed(node.named_children))
        while waiting:
            child = waiting.pop()
            handler = self._handlers.get(child.type)
            if handler is None:
                waiting.extend(reversed(child.named_children))
            elif self._depth < _MAX_NESTING:
                self._depth += 1
                try:
                    handler(self, child)
                finally:
                    self._depth -= 1

    def nested(self, node: Node, qualname: str, body: Node | None) -> None:
        self.scope.append(qualname.rsplit(".", 1)[-1])
        self.kinds.append(self.outline.symbols[-1].kind)
        try:
            if body is not None:
                self.children(body)
            else:
                self.children(node)
        finally:
            self.scope.pop()
            self.kinds.pop()


def _base(w: _Walker, kind: str, owner: str, node: Node) -> None:
    """A base class or interface of ``owner``, as written at ``node``."""

    text = _text(node)
    w.scope.append(owner)
    try:
        w.ref(kind, _last_name(text), node, receiver=_receiver(text))
    finally:
        w.scope.pop()


def _callee(callee: Node | None) -> tuple[str, str]:
    """A callee's own name, and what it is reached through."""

    if callee is None:
        return "", ""
    if callee.end_byte - callee.start_byte <= _MAX_CALLEE_BYTES:
        text = _text(callee)
        return _last_name(text), _receiver(text)
    last = callee.named_children[-1] if callee.named_children else None
    if last is None or last.end_byte - last.start_byte > _MAX_CALLEE_BYTES:
        return "", ""
    return _last_name(_text(last)), ""


def _call(w: _Walker, node: Node, callee: Node | None) -> None:
    name, receiver = _callee(callee)
    w.ref("call", name, node, receiver=receiver)


# -- Python ------------------------------------------------------------------


def _py_doc(body: Node | None) -> str:
    if body is None:
        return ""
    for statement in body.named_children:
        if statement.type == "expression_statement" and statement.named_children:
            first = statement.named_children[0]
            if first.type == "string":
                return _clean_string(_text(first))
        return ""
    return ""


def _py_function(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    body = node.child_by_field_name("body")
    kind = "method" if w.kinds[-1:] == ["class"] else "function"
    qualname = w.add_symbol(
        node, kind, name, doc=_py_doc(body), exported=not name.startswith("_")
    )
    w.nested(node, qualname, body)


def _py_class(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    body = node.child_by_field_name("body")
    qualname = w.add_symbol(
        node, "class", name, doc=_py_doc(body), exported=not name.startswith("_")
    )
    supers = node.child_by_field_name("superclasses")
    if supers is not None:
        for base in supers.named_children:
            if base.type in {"identifier", "attribute"}:
                _base(w, "extends", name, base)
    w.nested(node, qualname, body)


def _py_import(w: _Walker, node: Node) -> None:
    if node.type == "import_from_statement":
        module = _text(node.child_by_field_name("module_name"))
        bindings: list[Binding] = []
        for item in node.children_by_field_name("name"):
            if item.type == "aliased_import":
                original = _text(item.child_by_field_name("name"))
                local = _text(item.child_by_field_name("alias")) or original
            else:
                original = local = _text(item)
            if original:
                bindings.append(Binding(local, original))
        if any(child.type == "wildcard_import" for child in node.named_children):
            bindings.append(Binding("*", "*"))
        w.ref("import", module, node, names=bindings)
        # ``from pkg import sub`` may name a submodule; offer it too, binding the
        # module. When it is a plain name it resolves to ``pkg`` again, and the
        # index keeps the name's binding instead.
        joiner = "" if module.endswith(".") else "."
        for binding in bindings:
            if binding.name != "*":
                w.ref(
                    "import",
                    f"{module}{joiner}{binding.name}",
                    node,
                    names=[Binding(binding.local, "")],
                )
        return
    for item in node.children_by_field_name("name"):
        if item.type == "aliased_import":
            module = _text(item.child_by_field_name("name"))
            alias = _text(item.child_by_field_name("alias"))
            w.ref("import", module, node, names=[Binding(alias or module, "")])
        elif item.type == "dotted_name":
            module = _text(item)
            w.ref("import", module, node, names=[Binding(module, "")])


def _py_call(w: _Walker, node: Node) -> None:
    _call(w, node, node.child_by_field_name("function"))
    w.children(node)


def _py_assignment(w: _Walker, node: Node) -> None:
    # Module-level CONSTANTS are part of a module's public surface.
    if not w.scope:
        left = node.child_by_field_name("left")
        name = _text(left)
        if left is not None and left.type == "identifier" and name.isupper():
            w.add_symbol(node, "constant", name, exported=not name.startswith("_"))
    w.children(node)


# -- JavaScript / TypeScript -------------------------------------------------


def _js_exported(node: Node) -> bool:
    parent = node.parent
    return parent is not None and parent.type == "export_statement"


def _js_function(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    if not name:
        w.children(node)
        return
    kind = "method" if node.type == "method_definition" else "function"
    qualname = w.add_symbol(node, kind, name, exported=_js_exported(node))
    w.nested(node, qualname, node.child_by_field_name("body"))


def _js_class(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    kind = {
        "interface_declaration": "interface",
        "type_alias_declaration": "type",
        "enum_declaration": "type",
    }.get(node.type, "class")
    qualname = w.add_symbol(node, kind, name, exported=_js_exported(node))
    for child in node.named_children:
        if child.type in {
            "class_heritage",
            "extends_clause",
            "implements_clause",
            "extends_type_clause",
        }:
            for clause in [child, *child.named_children]:
                if clause.type in {"extends_clause", "extends_type_clause"}:
                    for base in clause.named_children:
                        _base(w, "extends", name, base)
                elif clause.type == "implements_clause":
                    for base in clause.named_children:
                        _base(w, "implements", name, base)
                elif (
                    clause.type in {"identifier", "member_expression"}
                    and child.type == "class_heritage"
                ):
                    _base(w, "extends", name, clause)
    w.nested(node, qualname, node.child_by_field_name("body"))


def _js_variable(w: _Walker, node: Node) -> None:
    name_node = node.child_by_field_name("name")
    value = node.child_by_field_name("value")
    name = _text(name_node)
    if name_node is not None and name_node.type == "identifier" and value is not None:
        declaration = node.parent
        exported = declaration is not None and _js_exported(declaration)
        if value.type in {"arrow_function", "function_expression", "function"}:
            qualname = w.add_symbol(node, "function", name, exported=exported)
            w.nested(node, qualname, value.child_by_field_name("body"))
            return
        if not w.scope and (exported or name.isupper()):
            w.add_symbol(node, "constant", name, exported=exported)
    w.children(node)


def _js_specifiers(node: Node, kind: str) -> list[Binding]:
    """``a, b as c`` from ``{ a, b as c }`` (import or export specifiers)."""

    bindings: list[Binding] = []
    for spec in node.named_children:
        if spec.type == kind:
            name = _text(spec.child_by_field_name("name"))
            alias = _text(spec.child_by_field_name("alias"))
            if name:
                bindings.append(Binding(alias or name, name))
    return bindings


def _js_import(w: _Walker, node: Node) -> None:
    bindings: list[Binding] = []
    for child in node.named_children:
        if child.type == "import_clause":
            for part in child.named_children:
                if part.type == "identifier":
                    bindings.append(Binding(_text(part), "default"))
                elif part.type == "namespace_import":
                    bindings.extend(
                        Binding(_text(ident), "")
                        for ident in part.named_children
                        if ident.type == "identifier"
                    )
                elif part.type == "named_imports":
                    bindings.extend(_js_specifiers(part, "import_specifier"))
        elif child.type == "import_require_clause":
            # TypeScript: ``import x = require("m")`` binds the module.
            ident = next(
                (c for c in child.named_children if c.type == "identifier"), None
            )
            required = child.child_by_field_name("source")
            if required is not None:
                w.ref(
                    "import",
                    _clean_string(_text(required)),
                    node,
                    names=[Binding(_text(ident), "")] if ident is not None else [],
                )
    source = node.child_by_field_name("source")
    if source is not None:
        w.ref("import", _clean_string(_text(source)), node, names=bindings)
    w.children(node)


def _js_export(w: _Walker, node: Node) -> None:
    source = node.child_by_field_name("source")
    if source is None:
        w.children(node)
        return
    # A re-export: the names pass through this file to its importers.
    bindings: list[Binding] = []
    for child in node.named_children:
        if child.type == "export_clause":
            bindings.extend(_js_specifiers(child, "export_specifier"))
        elif child.type == "namespace_export":
            bindings.extend(
                Binding(_text(ident), "")
                for ident in child.named_children
                if ident.type == "identifier"
            )
    w.ref(
        "import",
        _clean_string(_text(source)),
        node,
        names=bindings or [Binding("*", "*")],
    )


def _require_bindings(call: Node) -> list[Binding]:
    """What ``const x = require("m")`` or ``const { a, b: c } = require("m")`` binds."""

    declarator = call.parent
    if declarator is None or declarator.type != "variable_declarator":
        return []
    target = declarator.child_by_field_name("name")
    if target is None:
        return []
    if target.type == "identifier":
        return [Binding(_text(target), "")]
    bindings: list[Binding] = []
    if target.type == "object_pattern":
        for item in target.named_children:
            if item.type == "shorthand_property_identifier_pattern":
                bindings.append(Binding(_text(item), _text(item)))
            elif item.type == "pair_pattern":
                key = _text(item.child_by_field_name("key"))
                value = item.child_by_field_name("value")
                if key and value is not None and value.type == "identifier":
                    bindings.append(Binding(_text(value), key))
    return bindings


def _js_call(w: _Walker, node: Node) -> None:
    function = node.child_by_field_name("function")
    name, receiver = _callee(function)
    arguments = node.child_by_field_name("arguments")
    if name in {"require", "import"} and arguments is not None:
        for argument in arguments.named_children:
            if argument.type == "string":
                w.ref(
                    "import",
                    _clean_string(_text(argument)),
                    node,
                    names=_require_bindings(node),
                )
    else:
        w.ref("call", name, node, receiver=receiver)
    w.children(node)


# -- Rust, Go, Java, C/C++ ---------------------------------------------------


def _named(kind: str, *, body_field: str = "body") -> Callable[[_Walker, Node], None]:
    def handle(w: _Walker, node: Node) -> None:
        name_node = node.child_by_field_name("name")
        if name_node is None:
            w.children(node)
            return
        name = _text(name_node)
        exported = (
            name[:1].isupper()
            if w.language == "go"
            else ("pub" in _text(node)[:12] if w.language == "rust" else True)
        )
        qualname = w.add_symbol(node, kind, name, exported=exported)
        w.nested(node, qualname, node.child_by_field_name(body_field))

    return handle


def _rust_impl(w: _Walker, node: Node) -> None:
    type_name = _last_name(_text(node.child_by_field_name("type")))
    trait = node.child_by_field_name("trait")
    if trait is not None and type_name:
        _base(w, "implements", type_name, trait)
    if type_name:
        w.scope.append(type_name)
        try:
            body = node.child_by_field_name("body")
            if body is not None:
                w.children(body)
        finally:
            w.scope.pop()


def _rust_path(prefix: list[str], path: str) -> str:
    return "::".join(part for part in [*prefix, path] if part)


def _rust_use_items(node: Node, prefix: list[str]) -> list[tuple[str, Binding]]:
    """``(module path, binding)`` for every name a ``use`` tree brings in."""

    kind = node.type
    if kind == "scoped_identifier":
        name = _text(node.child_by_field_name("name"))
        module = _rust_path(prefix, _text(node.child_by_field_name("path")))
        return [(module, Binding(name, name))] if name else []
    if kind == "identifier":
        name = _text(node)
        if prefix:
            return [(_rust_path(prefix, ""), Binding(name, name))]
        return [(name, Binding(name, ""))]
    if kind in {"self", "crate", "super"} and prefix:
        # ``use a::b::{self, c}``: ``self`` is the module named by the prefix.
        return [(_rust_path(prefix, ""), Binding(prefix[-1].split("::")[-1], ""))]
    if kind == "use_as_clause":
        path = node.child_by_field_name("path")
        alias = _text(node.child_by_field_name("alias"))
        if path is None or not alias:
            return []
        if path.type == "scoped_identifier":
            name = _text(path.child_by_field_name("name"))
            module = _rust_path(prefix, _text(path.child_by_field_name("path")))
            return [(module, Binding(alias, name))] if name else []
        name = _text(path)
        if prefix:
            return [(_rust_path(prefix, ""), Binding(alias, name))]
        return [(name, Binding(alias, ""))]
    if kind == "scoped_use_list":
        inner = [*prefix, _text(node.child_by_field_name("path"))]
        listed = node.child_by_field_name("list")
        return _rust_use_items(listed, inner) if listed is not None else []
    if kind == "use_list":
        items: list[tuple[str, Binding]] = []
        for child in node.named_children:
            items.extend(_rust_use_items(child, prefix))
        return items
    if kind == "use_wildcard":
        wildcard = next(iter(node.named_children), None)
        module = _rust_path(prefix, _text(wildcard))
        return [(module, Binding("*", "*"))] if module else []
    return []


def _rust_use(w: _Walker, node: Node) -> None:
    argument = node.child_by_field_name("argument")
    if argument is None:
        return
    for module, binding in _rust_use_items(argument, []):
        w.ref("import", module, node, names=[binding])
        if binding.name not in {"", "*"} and module:
            # ``use a::b`` may name the module ``a/b.rs``; offer it too, as
            # Python's ``from pkg import sub`` does.
            w.ref(
                "import",
                f"{module}::{binding.name}",
                node,
                names=[Binding(binding.local, "")],
            )


def _go_package_name(path: str) -> str:
    """The name a Go import path is used by when it is not given one."""

    parts = [part for part in path.split("/") if part]
    if len(parts) > 1 and re.fullmatch(r"v\d+", parts[-1]):
        parts = parts[:-1]  # a major-version suffix: example.com/mod/v2
    name = parts[-1] if parts else path
    name = re.sub(r"\.v\d+$", "", name)  # gopkg.in/yaml.v3
    return name.removeprefix("go-").replace("-", "_")


def _go_import(w: _Walker, node: Node) -> None:
    path = _clean_string(_text(node.child_by_field_name("path")))
    name_node = node.child_by_field_name("name")
    if name_node is None:
        bindings = [Binding(_go_package_name(path), "")]
    elif name_node.type == "dot":
        bindings = [Binding("*", "*")]
    elif name_node.type == "blank_identifier":
        bindings = []
    else:
        bindings = [Binding(_text(name_node), "")]
    w.ref("import", path, node, names=bindings)


def _go_type(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    type_node = node.child_by_field_name("type")
    kind = (
        "interface"
        if type_node is not None and type_node.type == "interface_type"
        else "class"
    )
    w.add_symbol(node, kind, name, exported=name[:1].isupper())
    w.children(node)


def _go_method(w: _Walker, node: Node) -> None:
    receiver = _text(node.child_by_field_name("receiver"))
    receiver_type = re.findall(r"\*?\s*(\w+)\s*\)?$", receiver.strip("() "))
    name = _text(node.child_by_field_name("name"))
    owner = receiver_type[-1] if receiver_type else ""
    if owner:
        w.scope.append(owner)
    try:
        qualname = w.add_symbol(node, "method", name, exported=name[:1].isupper())
        w.nested(node, qualname, node.child_by_field_name("body"))
    finally:
        if owner:
            w.scope.pop()


def _java_class(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    kind = "interface" if node.type == "interface_declaration" else "class"
    qualname = w.add_symbol(node, kind, name, exported="public" in _text(node)[:40])
    superclass = node.child_by_field_name("superclass")
    interfaces = node.child_by_field_name("interfaces")
    if superclass is not None:
        for base in superclass.named_children:
            _base(w, "extends", name, base)
    if interfaces is not None:
        for base in interfaces.named_children:
            for item in [base, *base.named_children]:
                if item.type == "type_identifier":
                    _base(w, "implements", name, item)
    w.nested(node, qualname, node.child_by_field_name("body"))


def _java_import(w: _Walker, node: Node) -> None:
    text = " ".join(_text(node).split())
    static = re.match(r"import\s+static\s", text) is not None
    body = re.sub(r"^import\s+(?:static\s+)?", "", text).strip(" ;")
    if body.endswith(".*"):
        w.ref("import", body[:-2], node, names=[Binding("*", "*")])
        return
    owner, _, name = body.rpartition(".")
    if static and owner:
        # ``import static a.b.C.m``: the member ``m`` of class ``C``.
        cls = owner.rpartition(".")[2]
        w.ref("import", owner, node, names=[Binding(name, f"{cls}.{name}")])
        return
    w.ref("import", body, node, names=[Binding(name, name)] if name else [])


def _java_call(w: _Walker, node: Node) -> None:
    owner = _text(node.child_by_field_name("object"))
    name = _text(node.child_by_field_name("name"))
    w.ref("call", name, node, receiver=_receiver(f"{owner}.{name}") if owner else "")
    w.children(node)


def _c_function(w: _Walker, node: Node) -> None:
    declarator = node.child_by_field_name("declarator")
    while declarator is not None and declarator.type not in {
        "identifier",
        "field_identifier",
        "qualified_identifier",
        "destructor_name",
        "operator_name",
    }:
        declarator = declarator.child_by_field_name("declarator")
    name = _last_name(_text(declarator)) if declarator is not None else ""
    if not name:
        w.children(node)
        return
    qualname = w.add_symbol(
        node,
        "method" if w.scope else "function",
        name,
        signature_node=node,
    )
    w.nested(node, qualname, node.child_by_field_name("body"))


def _c_type(w: _Walker, node: Node) -> None:
    name = _text(node.child_by_field_name("name"))
    if not name or node.child_by_field_name("body") is None:
        w.children(node)
        return
    qualname = w.add_symbol(node, "class", name)
    for child in node.named_children:
        if child.type == "base_class_clause":
            for base in child.named_children:
                if base.type in {"type_identifier", "qualified_identifier"}:
                    _base(w, "extends", name, base)
    w.nested(node, qualname, node.child_by_field_name("body"))


def _c_include(w: _Walker, node: Node) -> None:
    path = node.child_by_field_name("path")
    w.ref("import", _text(path).strip('<>"'), node)


def _generic_call(w: _Walker, node: Node) -> None:
    _call(w, node, node.child_by_field_name("function"))
    w.children(node)


_JS: dict[str, Callable[[_Walker, Node], None]] = {
    "function_declaration": _js_function,
    "generator_function_declaration": _js_function,
    "method_definition": _js_function,
    "class_declaration": _js_class,
    "abstract_class_declaration": _js_class,
    "interface_declaration": _js_class,
    "type_alias_declaration": _js_class,
    "enum_declaration": _js_class,
    "variable_declarator": _js_variable,
    "import_statement": _js_import,
    "export_statement": _js_export,
    "call_expression": _js_call,
}

_HANDLERS: dict[str, dict[str, Callable[[_Walker, Node], None]]] = {
    "python": {
        "function_definition": _py_function,
        "class_definition": _py_class,
        "import_statement": _py_import,
        "import_from_statement": _py_import,
        "call": _py_call,
        "assignment": _py_assignment,
    },
    "javascript": _JS,
    "typescript": _JS,
    "tsx": _JS,
    "rust": {
        "function_item": _named("function"),
        "struct_item": _named("class"),
        "enum_item": _named("type"),
        "trait_item": _named("interface"),
        "impl_item": _rust_impl,
        "use_declaration": _rust_use,
        "call_expression": _generic_call,
    },
    "go": {
        "function_declaration": _named("function"),
        "method_declaration": _go_method,
        "type_spec": _go_type,
        "import_spec": _go_import,
        "call_expression": _generic_call,
    },
    "java": {
        "class_declaration": _java_class,
        "interface_declaration": _java_class,
        "enum_declaration": _java_class,
        "record_declaration": _java_class,
        "method_declaration": _named("method"),
        "constructor_declaration": _named("method"),
        "import_declaration": _java_import,
        "method_invocation": _java_call,
    },
    "c": {
        "function_definition": _c_function,
        "struct_specifier": _c_type,
        "preproc_include": _c_include,
        "call_expression": _generic_call,
    },
    "cpp": {
        "function_definition": _c_function,
        "struct_specifier": _c_type,
        "class_specifier": _c_type,
        "preproc_include": _c_include,
        "call_expression": _generic_call,
    },
}


def _merge(references: list[Reference]) -> list[Reference]:
    """One reference per (kind, caller, callee, receiver), with every line and
    name it was seen with: one edge per pair is enough for the graph, and the
    lines say where to look."""

    merged: dict[tuple[str, str, str, str], Reference] = {}
    for reference in references:
        key = (reference.kind, reference.source, reference.target, reference.receiver)
        kept = merged.get(key)
        if kept is None:
            merged[key] = reference
            continue
        if reference.line not in kept.lines and len(kept.lines) < MAX_REFERENCE_LINES:
            kept.lines.append(reference.line)
        for binding in reference.names:
            if binding not in kept.names:
                kept.names.append(binding)
    return list(merged.values())


def extract(path: str, source: bytes) -> FileOutline:
    """The outline of one file; never raises on malformed source."""

    language = language_of(path)
    loc = source.count(b"\n") + (1 if source and not source.endswith(b"\n") else 0)
    outline = FileOutline(path=path, language=language, loc=loc)
    if language is None or len(source) > MAX_PARSE_BYTES or b"\x00" in source[:8192]:
        return outline
    parser = Parser(_grammar(language))
    tree = parser.parse(source)
    _Walker(language, outline).children(tree.root_node)
    outline.references = _merge(outline.references)
    return outline


def reference_json(reference: Reference) -> dict[str, Any]:
    return {
        "kind": reference.kind,
        "target": reference.target,
        "source": reference.source,
        "line": reference.line,
        "names": [[binding.local, binding.name] for binding in reference.names],
        "receiver": reference.receiver,
        "lines": list(reference.lines),
    }


def reference_from_json(item: dict[str, Any]) -> Reference:
    """The inverse of ``reference_json``; a malformed item raises KeyError,
    TypeError or ValueError."""

    return Reference(
        kind=str(item["kind"]),
        target=str(item["target"]),
        source=str(item["source"]),
        line=int(item["line"]),
        names=[Binding(str(local), str(name)) for local, name in item["names"]],
        receiver=str(item["receiver"]),
        lines=[int(line) for line in item["lines"]],
    )


def outline_json(outline: FileOutline) -> dict[str, Any]:
    return {
        "path": outline.path,
        "language": outline.language,
        "loc": outline.loc,
        "symbols": [vars(symbol) for symbol in outline.symbols],
        "references": [reference_json(reference) for reference in outline.references],
    }


def outline_from_json(data: dict[str, Any]) -> FileOutline:
    """The inverse of ``outline_json``; raises like ``reference_from_json``."""

    return FileOutline(
        path=str(data["path"]),
        language=data["language"],
        loc=int(data["loc"]),
        symbols=[Symbol(**item) for item in data["symbols"]],
        references=[reference_from_json(item) for item in data["references"]],
    )
