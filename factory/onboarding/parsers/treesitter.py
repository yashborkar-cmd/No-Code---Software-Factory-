"""Symbols from tree-sitter syntax trees (preferred backend when the binding loads)."""

from __future__ import annotations

import re
from functools import cache
from typing import Any

from factory.onboarding.parsers import RawSymbol

_MAX_SIGNATURE = 200

_CLASS_TYPES = {
    "python": {"class_definition"},
    "javascript": {"class_declaration", "class"},
    "typescript": {"class_declaration", "abstract_class_declaration", "class"},
    "java": {"class_declaration", "interface_declaration", "enum_declaration",
             "record_declaration"},
    "csharp": {"class_declaration", "interface_declaration", "struct_declaration",
               "record_declaration", "enum_declaration"},
}
_FUNCTION_TYPES = {
    "python": {"function_definition"},
    "javascript": {"function_declaration", "generator_function_declaration",
                   "method_definition"},
    "typescript": {"function_declaration", "generator_function_declaration",
                   "method_definition"},
    "java": {"method_declaration", "constructor_declaration"},
    "csharp": {"method_declaration", "constructor_declaration", "local_function_statement"},
}
_VALUE_FUNCTIONS = {"arrow_function", "function_expression", "function"}


def _load(language: str) -> Any:
    if language == "python":
        import tree_sitter_python as module

        return module.language()
    if language == "javascript":
        import tree_sitter_javascript as module

        return module.language()
    if language == "typescript":
        import tree_sitter_typescript as module

        return module.language_typescript()
    if language == "java":
        import tree_sitter_java as module

        return module.language()
    if language == "csharp":
        import tree_sitter_c_sharp as module

        return module.language()
    raise ValueError(f"no tree-sitter grammar for {language}")


@cache
def parser_for(language: str) -> Any:
    from tree_sitter import Language, Parser

    return Parser(Language(_load(language)))


def _text(source: bytes, start: int, end: int) -> str:
    return source[start:end].decode("utf-8", errors="replace")


def _signature(source: bytes, node: Any) -> str:
    body = node.child_by_field_name("body")
    end = body.start_byte if body is not None else node.end_byte
    text = re.sub(r"\s+", " ", _text(source, node.start_byte, end)).strip().rstrip(":").strip()
    return text[:_MAX_SIGNATURE]


def _name(source: bytes, node: Any) -> str | None:
    name = node.child_by_field_name("name")
    return _text(source, name.start_byte, name.end_byte) if name is not None else None


def _name_line(node: Any) -> int:
    name = node.child_by_field_name("name")
    return (name or node).start_point[0] + 1


def parse(language: str, text: str) -> list[RawSymbol]:
    source = text.encode("utf-8")
    tree = parser_for(language).parse(source)
    classes = _CLASS_TYPES[language]
    functions = _FUNCTION_TYPES[language]
    symbols: list[RawSymbol] = []

    def outer(node: Any) -> Any:
        """Include decorators (Python) so the range covers them."""
        parent = node.parent
        return parent if parent is not None and parent.type == "decorated_definition" else node

    def visit(node: Any, owners: list[str], owner_kind: str | None) -> None:
        for child in node.children:
            kind = child.type
            if kind in classes:
                name = _name(source, child)
                if name:
                    span = outer(child)
                    qual = ".".join([*owners, name])
                    symbols.append(RawSymbol("class", name, qual, span.start_point[0] + 1,
                                             span.end_point[0] + 1, _signature(source, child),
                                             _name_line(child)))
                    visit(child, [*owners, name], "class")
                    continue
            if kind in functions:
                name = _name(source, child)
                if name:
                    span = outer(child)
                    is_method = owner_kind == "class"
                    qual = ".".join([*owners, name])
                    symbols.append(RawSymbol("method" if is_method else "function", name, qual,
                                             span.start_point[0] + 1, span.end_point[0] + 1,
                                             _signature(source, child), _name_line(child)))
                    visit(child, [*owners, name], "function")
                    continue
            if kind == "variable_declarator" and language in ("javascript", "typescript") \
                    and owner_kind is None:
                value = child.child_by_field_name("value")
                name = _name(source, child)
                if value is not None and value.type in _VALUE_FUNCTIONS and name:
                    statement = child.parent if child.parent is not None else child
                    sig_end = (value.child_by_field_name("body") or value).start_byte
                    signature = re.sub(r"\s+", " ", _text(
                        source, statement.start_byte, sig_end)).strip()[:_MAX_SIGNATURE]
                    symbols.append(RawSymbol("function", name, name,
                                             statement.start_point[0] + 1,
                                             value.end_point[0] + 1, signature,
                                             _name_line(child)))
                    continue
            visit(child, owners, owner_kind)

    visit(tree.root_node, [], None)
    return sorted(symbols, key=lambda s: (s.start, s.end))
