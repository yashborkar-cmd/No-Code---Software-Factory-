"""Python symbols from the standard `ast` module (fallback backend)."""

from __future__ import annotations

import ast

from factory.onboarding.parsers import RawSymbol

_MAX_SIGNATURE = 200


def _signature(node: ast.AST) -> str:
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases)
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    assert isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{prefix} {node.name}({ast.unparse(node.args)}){returns}"[:_MAX_SIGNATURE]


def _start(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    lines = [d.lineno for d in node.decorator_list] + [node.lineno]
    return min(lines)


def parse(text: str) -> list[RawSymbol]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    symbols: list[RawSymbol] = []

    def visit(body: list[ast.stmt], owner: str | None, in_function: bool) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                qual = f"{owner}.{node.name}" if owner else node.name
                symbols.append(RawSymbol("class", node.name, qual, _start(node),
                                         node.end_lineno or node.lineno, _signature(node),
                                         node.lineno))
                visit(node.body, qual, False)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                is_method = owner is not None and not in_function
                qual = f"{owner}.{node.name}" if owner else node.name
                symbols.append(RawSymbol("method" if is_method else "function", node.name,
                                         qual, _start(node), node.end_lineno or node.lineno,
                                         _signature(node), node.lineno))
                visit(node.body, qual, True)

    visit(tree.body, None, False)
    return symbols
