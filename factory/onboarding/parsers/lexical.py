"""Lexical symbol scanner for JavaScript, TypeScript, Java and C# (fallback backend).

Comments and string contents are masked first (same length, newlines kept), so braces
and keywords inside them never count. Declarations are found with regexes on the
masked text; their bodies by brace matching. Best effort, deterministic.
"""

from __future__ import annotations

import bisect
import re

from factory.onboarding.parsers import RawSymbol

_MAX_SIGNATURE = 200
_KEYWORDS = frozenset({"if", "for", "foreach", "while", "switch", "catch", "return", "new",
                       "else", "do", "try", "using", "lock", "typeof", "nameof", "sizeof",
                       "synchronized", "function", "constructor", "super", "this", "await",
                       "throw", "yield", "delete", "in", "of", "case", "default", "when"})
_REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^") | {""}
_WORD = re.compile(r"[\w$]+")


# ---- masking -----------------------------------------------------------------------


def mask(text: str, language: str) -> str:
    """Blank out comments and the contents of string, char, template and regex literals."""
    out = list(text)
    n = len(text)
    i = 0
    prev = ""  # last significant character outside literals

    def blank(a: int, b: int) -> None:
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            end = text.find("\n", i)
            end = n if end == -1 else end
            blank(i, end)
            i = end
            continue
        if c == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            blank(i, end)
            i = end
            continue
        if language == "java" and text.startswith('"""', i):
            end = text.find('"""', i + 3)
            end = n if end == -1 else end + 3
            blank(i + 3, end - 3)
            i, prev = end, '"'
            continue
        if language == "csharp" and c in "@$" and (nxt == '"' or (
                nxt in "@$" and i + 2 < n and text[i + 2] == '"')):
            start = i + (1 if nxt == '"' else 2)
            verbatim = "@" in text[i:start]
            j = start + 1
            while j < n:
                if verbatim and text[j] == '"' and j + 1 < n and text[j + 1] == '"':
                    j += 2
                    continue
                if not verbatim and text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"' or (not verbatim and text[j] == "\n"):
                    break
                j += 1
            blank(start + 1, j)
            i, prev = j + 1, '"'
            continue
        quotes = "\"'`" if language in ("javascript", "typescript") else "\"'"
        is_regex = (c == "/" and language in ("javascript", "typescript")
                    and (prev in _REGEX_PREV))
        if c in quotes or is_regex:
            j = i + 1
            in_class = False
            while j < n:
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if is_regex and ch == "[":
                    in_class = True
                elif is_regex and ch == "]":
                    in_class = False
                elif ch == c and not in_class:
                    break
                if ch == "\n" and c != "`":
                    break
                j += 1
            blank(i + 1, j)
            i, prev = j + 1, '"'
            continue
        if not c.isspace():
            prev = c if not (c.isalnum() or c in "_$") else "a"
            if prev == "a":
                word = _WORD.match(text, i)
                if word and word.group(0) in ("return", "typeof", "case", "yield", "await"):
                    prev = ""
                if word:
                    i += len(word.group(0))
                    continue
        i += 1
    return "".join(out)


# ---- helpers -----------------------------------------------------------------------


class _Lines:
    def __init__(self, text: str) -> None:
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)


def match_close(masked: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index of the bracket closing the one at `start` (or the end of the text)."""
    depth = 0
    for k in range(start, len(masked)):
        ch = masked[k]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return k
    return len(masked) - 1


def _skip_ws(masked: str, k: int) -> int:
    while k < len(masked) and masked[k].isspace():
        k += 1
    return k


def _body_end(masked: str, k: int) -> int | None:
    """From the first `{` at or after `k` (before any `;`), the index of its `}`.
    For `=>` expression bodies, the next `;` at the same depth."""
    k = _skip_ws(masked, k)
    if masked.startswith("=>", k):
        k = _skip_ws(masked, k + 2)
        if k < len(masked) and masked[k] == "{":
            return match_close(masked, k, "{", "}")
        depth = 0
        for j in range(k, len(masked)):
            ch = masked[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    return j - 1
                depth -= 1
            elif ch == ";" and depth == 0:
                return j
        return len(masked) - 1
    if k < len(masked) and masked[k] == "{":
        return match_close(masked, k, "{", "}")
    return None


def _signature(text: str, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", text[start:end]).strip()[:_MAX_SIGNATURE]


# ---- per language patterns ---------------------------------------------------------

_JS_CLASS = re.compile(r"\b(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+"
                       r"([A-Za-z_$][\w$]*)[^{;]*\{")
_JS_FUNC = re.compile(r"\b(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*"
                      r"([A-Za-z_$][\w$]*)\s*(?:<[^>(]*>)?\s*\(")
_JS_ARROW = re.compile(r"^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*"
                       r"(?::[^=\n]+)?=\s*(?:async\s+)?(?:function\b[^(]*\(|(\())", re.MULTILINE)
_JS_ARROW_SIMPLE = re.compile(r"^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)"
                              r"\s*=\s*(?:async\s+)?[A-Za-z_$][\w$]*\s*=>", re.MULTILINE)
_JS_METHOD = re.compile(r"^[ \t]*(?:(?:public|private|protected|static|async|readonly|"
                        r"override|abstract|get|set)\s+)*\*?\s*([A-Za-z_$#][\w$]*)\s*"
                        r"(?:<[^>(]*>)?\s*\(", re.MULTILINE)
_JVM_CLASS = re.compile(r"\b(?:class|interface|enum|record|struct)\s+([A-Za-z_]\w*)[^{;]*\{")
_JAVA_MODS = (r"public|protected|private|static|final|abstract|synchronized|native|default|"
              r"strictfp")
_CS_MODS = (r"public|protected|private|internal|static|virtual|override|abstract|async|"
            r"sealed|extern|new|partial|unsafe|readonly")
_TYPE = r"(?:[\w.$?]+(?:<[^;{}()]*>)?(?:\[\])*\??\s+)"


def _jvm_method(mods: str) -> re.Pattern[str]:
    return re.compile(r"^[ \t]*(?:(?:" + mods + r")\s+)*(?:<[^>]+>\s+)?" + _TYPE + r"?"
                      r"([A-Za-z_]\w*)\s*(?:<[^>(]*>)?\s*\(", re.MULTILINE)


_JAVA_METHOD = _jvm_method(_JAVA_MODS)
_CS_METHOD = _jvm_method(_CS_MODS)


def parse(language: str, text: str) -> list[RawSymbol]:
    masked = mask(text, language)
    lines = _Lines(text)
    depth_at = _depths(masked)
    classes: list[tuple[str, int, int, int, int]] = []  # name, decl, body_open, end, depth
    class_re = _JS_CLASS if language in ("javascript", "typescript") else _JVM_CLASS
    for m in class_re.finditer(masked):
        body_open = m.end() - 1
        end = match_close(masked, body_open, "{", "}")
        classes.append((m.group(1), m.start(1), body_open, end, depth_at[body_open]))
    symbols: list[RawSymbol] = []
    for name, decl, body_open, end, _ in classes:
        qual = ".".join([c[0] for c in _owners(classes, decl)] + [name])
        start = _decl_start(text, decl)
        symbols.append(RawSymbol("class", name, qual, lines.line(start), lines.line(end),
                                 _signature(text, start, body_open), lines.line(decl)))
    method_re = {"java": _JAVA_METHOD, "csharp": _CS_METHOD}.get(language, _JS_METHOD)
    for m in method_re.finditer(masked):
        name = m.group(1)
        owner = _direct_owner(classes, m.start(1), depth_at)
        if owner is None or name in _KEYWORDS:
            continue
        close = match_close(masked, m.end() - 1, "(", ")")
        after = _skip_ws(masked, close + 1)
        if language in ("javascript", "typescript") and masked.startswith(":", after):
            brace = masked.find("{", after)
            semi = masked.find(";", after)
            after = brace if brace != -1 and (semi == -1 or brace < semi) else after
        elif (language == "java" and masked.startswith("throws", after)) or (
                language == "csharp" and masked.startswith("where", after)):
            after = masked.find("{", after)
        body_end = _body_end(masked, after) if after != -1 else None
        if body_end is None and not masked.startswith(";", after):
            continue
        quals = [c[0] for c in _owners(classes, m.start(1))]
        start = _decl_start(text, m.start(), first_line=True)
        end = body_end if body_end is not None else after
        symbols.append(RawSymbol("method", name, ".".join([*quals, name]), lines.line(start),
                                 lines.line(end), _signature(text, start, after),
                                 lines.line(m.start(1))))
    if language in ("javascript", "typescript"):
        symbols += _js_functions(text, masked, lines, classes, depth_at)
    return sorted(symbols, key=lambda s: (s.start, s.end))


def _depths(masked: str) -> list[int]:
    depths = [0] * (len(masked) + 1)
    depth = 0
    for k, ch in enumerate(masked):
        depths[k] = depth
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
    depths[len(masked)] = depth
    return depths


def _owners(classes, pos: int) -> list:
    return sorted((c for c in classes if c[2] < pos < c[3]), key=lambda c: c[2])


def _direct_owner(classes, pos: int, depth_at: list[int]):
    owners = _owners(classes, pos)
    if not owners:
        return None
    inner = owners[-1]
    return inner if depth_at[pos] == inner[4] + 1 else None


def _decl_start(text: str, pos: int, first_line: bool = False) -> int:
    """Start of the line holding `pos` (methods: skip leading blank lines of the match)."""
    if first_line:
        while pos < len(text) and text[pos] in "\r\n":
            pos += 1
    return text.rfind("\n", 0, pos) + 1


def _js_functions(text, masked, lines, classes, depth_at) -> list[RawSymbol]:
    found: list[RawSymbol] = []
    seen: set[int] = set()
    for pattern in (_JS_FUNC, _JS_ARROW, _JS_ARROW_SIMPLE):
        for m in pattern.finditer(masked):
            if m.start(1) in seen or _direct_owner(classes, m.start(1), depth_at):
                continue
            if pattern is not _JS_FUNC and depth_at[m.start(1)] != 0:
                continue
            seen.add(m.start(1))
            if pattern is _JS_ARROW_SIMPLE:
                arrow = masked.find("=>", m.start(1))
                body_from = arrow
            else:
                paren = m.end() - 1 if masked[m.end() - 1] == "(" else masked.find("(", m.end())
                close = match_close(masked, paren, "(", ")")
                after = _skip_ws(masked, close + 1)
                if masked.startswith(":", after):
                    arrow_at = masked.find("=>", after)
                    brace_at = masked.find("{", after)
                    after = min(x for x in (arrow_at, brace_at) if x != -1) if (
                        arrow_at != -1 or brace_at != -1) else after
                body_from = after
            end = _body_end(masked, body_from)
            if end is None:
                continue
            start = _decl_start(text, m.start(1))
            found.append(RawSymbol("function", m.group(1), m.group(1), lines.line(start),
                                   lines.line(end), _signature(text, start, body_from),
                                   lines.line(m.start(1))))
    return found
