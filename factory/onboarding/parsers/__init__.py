"""Source parsers for the code index.

A parser turns one file's text into `RawSymbol`s (classes, functions, methods with
lines and signatures). Two backends: tree-sitter (when its native binding loads) and a
deterministic fallback (Python's `ast` for Python, a lexical scanner for JavaScript,
TypeScript, Java and C#). Routes are extracted by `factory.onboarding.routes` from the
text and the symbols, the same way for both backends.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

log = logging.getLogger(__name__)

LANGUAGES_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".java": "java",
    ".cs": "csharp",
}


@dataclass(frozen=True)
class RawSymbol:
    kind: str           # class, function, method
    name: str
    qualname: str       # Class.method for methods
    start: int          # 1-based, inclusive
    end: int
    signature: str
    name_line: int = 0  # line of the name; annotations between `start` and it are its own


def language_for(path: str) -> str | None:
    suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if path.endswith(".d.ts"):
        return None
    return LANGUAGES_BY_SUFFIX.get(suffix)


@lru_cache(maxsize=1)
def treesitter_available() -> bool:
    """True when the tree-sitter binding and the grammars load on this host."""
    try:
        from factory.onboarding.parsers import treesitter

        treesitter.parser_for("python")
    except Exception as exc:  # ImportError, OSError (blocked DLL), version mismatch
        log.warning("tree-sitter unavailable, using the fallback parsers: %s",
                    type(exc).__name__)
        return False
    return True


def backend_name(prefer: str | None = None) -> str:
    """`treesitter` or `fallback`. `prefer="fallback"` forces the fallback."""
    if prefer == "fallback":
        return "fallback"
    return "treesitter" if treesitter_available() else "fallback"


def parse(language: str, text: str, backend: str) -> list[RawSymbol]:
    if backend == "treesitter":
        from factory.onboarding.parsers import treesitter

        return treesitter.parse(language, text)
    if language == "python":
        from factory.onboarding.parsers import python_ast

        return python_ast.parse(text)
    from factory.onboarding.parsers import lexical

    return lexical.parse(language, text)
