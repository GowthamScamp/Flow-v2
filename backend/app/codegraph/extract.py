"""One source file → its outline: symbols, imports, calls and inheritance.

Parsing is tree-sitter (C, fast); the walk over the syntax tree is a single
pass with a small table per language. No model, no network, no tokens.
Languages without a grammar here still get a file node and line count.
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


@dataclass
class Reference:
    kind: str  # import | call | extends | implements
    target: str
    #: Qualified name of the enclosing symbol ("" for file level).
    source: str
    line: int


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
    stripped = raw.strip()
    for quote in ('"""', "'''", '"', "'", "`"):
        if (
            stripped.startswith(quote)
            and stripped.endswith(quote)
            and len(stripped) >= 2 * len(quote)
        ):
            stripped = stripped[len(quote) : -len(quote)]
            break
    stripped = re.sub(r"^[rbuf]+(?=[\"'])", "", stripped)
    return " ".join(stripped.split())[:_DOC_CHARS]


def _last_name(text: str) -> str:
    """The callee's own name: ``a.b.c()`` → ``c``; ``ns::f`` → ``f``;
    ``App().start`` → ``start``."""

    cleaned = re.sub(r"<[^<>]*>", "", text)
    previous = None
    while previous != cleaned:
        # Drop argument lists innermost first, so a chained call keeps its tail.
        previous = cleaned
        cleaned = re.sub(r"\([^()]*\)", "", cleaned)
    cleaned = cleaned.split("(", 1)[0]
    parts = re.split(r"\.|::|->", cleaned)
    return parts[-1].strip() if parts else ""


class _Walker:
    def __init__(self, language: str, outline: FileOutline) -> None:
        self.language = language
        self.outline = outline
        self.scope: list[str] = []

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

    def ref(self, kind: str, target: str, node: Node) -> None:
        target = target.strip()
        if target:
            self.outline.references.append(
                Reference(
                    kind, target[:300], ".".join(self.scope), node.start_point[0] + 1
                )
            )

    def children(self, node: Node) -> None:
        for child in node.named_children:
            self.visit(child)

    def nested(self, node: Node, qualname: str, body: Node | None) -> None:
        self.scope.append(qualname.rsplit(".", 1)[-1])
        try:
            if body is not None:
                self.children(body)
            else:
                self.children(node)
        finally:
            self.scope.pop()

    def visit(self, node: Node) -> None:
        handler = _HANDLERS.get(self.language, {}).get(node.type)
        if handler is not None:
            handler(self, node)
        else:
            self.children(node)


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
    kind = "method" if w.scope and w.scope[-1][:1].isupper() else "function"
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
                w.scope.append(name)
                w.ref("extends", _last_name(_text(base)), base)
                w.scope.pop()
    w.nested(node, qualname, body)


def _py_import(w: _Walker, node: Node) -> None:
    if node.type == "import_from_statement":
        module = _text(node.child_by_field_name("module_name"))
        w.ref("import", module, node)
        # ``from pkg import sub`` may name a submodule; offer it too. When it is
        # a plain name it resolves to ``pkg`` again, which adds nothing.
        joiner = "" if module.endswith(".") else "."
        for name in node.children_by_field_name("name"):
            if name.type == "aliased_import":
                name = name.child_by_field_name("name") or name
            if name.type == "dotted_name":
                w.ref("import", f"{module}{joiner}{_text(name)}", node)
        return
    for child in node.named_children:
        if child.type == "dotted_name":
            w.ref("import", _text(child), node)
        elif child.type == "aliased_import":
            w.ref("import", _text(child.child_by_field_name("name")), node)


def _py_call(w: _Walker, node: Node) -> None:
    w.ref("call", _last_name(_text(node.child_by_field_name("function"))), node)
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
            w.scope.append(name)
            for clause in [child, *child.named_children]:
                if clause.type in {"extends_clause", "extends_type_clause"}:
                    for base in clause.named_children:
                        w.ref("extends", _last_name(_text(base)), base)
                elif clause.type == "implements_clause":
                    for base in clause.named_children:
                        w.ref("implements", _last_name(_text(base)), base)
                elif (
                    clause.type in {"identifier", "member_expression"}
                    and child.type == "class_heritage"
                ):
                    w.ref("extends", _last_name(_text(clause)), clause)
            w.scope.pop()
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


def _js_import(w: _Walker, node: Node) -> None:
    source = node.child_by_field_name("source")
    if source is not None:
        w.ref("import", _clean_string(_text(source)), node)
    w.children(node)


def _js_call(w: _Walker, node: Node) -> None:
    function = node.child_by_field_name("function")
    name = _last_name(_text(function))
    if name in {"require", "import"} and node.child_by_field_name("arguments"):
        arguments = node.child_by_field_name("arguments")
        assert arguments is not None
        for argument in arguments.named_children:
            if argument.type == "string":
                w.ref("import", _clean_string(_text(argument)), node)
    else:
        w.ref("call", name, node)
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
        w.scope.append(type_name)
        w.ref("implements", _last_name(_text(trait)), trait)
        w.scope.pop()
    if type_name:
        w.scope.append(type_name)
        try:
            body = node.child_by_field_name("body")
            if body is not None:
                w.children(body)
        finally:
            w.scope.pop()


def _rust_use(w: _Walker, node: Node) -> None:
    argument = node.child_by_field_name("argument")
    w.ref("import", _text(argument).split("{", 1)[0].rstrip(":"), node)


def _go_import(w: _Walker, node: Node) -> None:
    path = node.child_by_field_name("path")
    w.ref("import", _clean_string(_text(path)), node)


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
    w.scope.append(name)
    if superclass is not None:
        for base in superclass.named_children:
            w.ref("extends", _last_name(_text(base)), base)
    if interfaces is not None:
        for base in interfaces.named_children:
            for item in [base, *base.named_children]:
                if item.type == "type_identifier":
                    w.ref("implements", _text(item), item)
    w.scope.pop()
    w.nested(node, qualname, node.child_by_field_name("body"))


def _java_import(w: _Walker, node: Node) -> None:
    text = _text(node).removeprefix("import").removeprefix(" static").strip(" ;")
    w.ref("import", text, node)


def _java_call(w: _Walker, node: Node) -> None:
    w.ref("call", _text(node.child_by_field_name("name")), node)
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
            w.scope.append(name)
            for base in child.named_children:
                if base.type in {"type_identifier", "qualified_identifier"}:
                    w.ref("extends", _last_name(_text(base)), base)
            w.scope.pop()
    w.nested(node, qualname, node.child_by_field_name("body"))


def _c_include(w: _Walker, node: Node) -> None:
    path = node.child_by_field_name("path")
    w.ref("import", _text(path).strip('<>"'), node)


def _generic_call(w: _Walker, node: Node) -> None:
    w.ref("call", _last_name(_text(node.child_by_field_name("function"))), node)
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
    "export_statement": lambda w, n: (
        _js_import(w, n) if n.child_by_field_name("source") else w.children(n)
    ),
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
    # One call edge per (caller, callee) is enough for the graph.
    seen: set[tuple[str, str, str]] = set()
    unique: list[Reference] = []
    for reference in outline.references:
        key = (reference.kind, reference.source, reference.target)
        if key in seen:
            continue
        seen.add(key)
        unique.append(reference)
    outline.references = unique
    return outline


def outline_json(outline: FileOutline) -> dict[str, Any]:
    return {
        "path": outline.path,
        "language": outline.language,
        "loc": outline.loc,
        "symbols": [vars(symbol) for symbol in outline.symbols],
        "references": [vars(reference) for reference in outline.references],
    }
