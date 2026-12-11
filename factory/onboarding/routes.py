"""HTTP route detection, shared by both parser backends.

Decorator and annotation routes (FastAPI, Flask, Spring, ASP.NET attributes) belong to
the function or method they annotate. Call routes (Express `app.get(...)`, ASP.NET
minimal `app.MapGet(...)`) belong to the function that contains the call, if any.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from factory.onboarding.parsers import RawSymbol
from factory.onboarding.parsers.lexical import mask, match_close

_HTTP = "get|post|put|patch|delete|options|head"


@dataclass(frozen=True)
class RawRoute:
    method: str
    path: str
    line: int
    handler: str | None
    receiver: str | None = None   # Express: the object the route is registered on
    end: int = 0                  # last line of a call route (its inline handler)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _read_string(text: str, quote_at: int) -> str | None:
    quote = text[quote_at]
    end = text.find(quote, quote_at + 1)
    if end == -1 or "\n" in text[quote_at + 1:end]:
        return None
    return text[quote_at + 1:end]


def join_path(prefix: str, path: str) -> str:
    if not prefix:
        joined = path or "/"
    elif not path:
        joined = prefix
    else:
        joined = prefix.rstrip("/") + "/" + path.lstrip("/")
    joined = re.sub(r"/{2,}", "/", joined)
    joined = joined if joined.startswith("/") else "/" + joined
    return joined.rstrip("/") or "/"


def _annotated(symbols: list[RawSymbol], line: int, kinds: tuple[str, ...]) -> RawSymbol | None:
    """The symbol an annotation on `line` belongs to.

    tree-sitter and `ast` ranges include a symbol's own decorators and annotations, so
    an annotation between a symbol's `start` and its name line is that symbol's. The
    lexical scanner starts symbols at their name, so otherwise the annotation belongs
    to the first symbol starting after it."""
    own = [s for s in symbols if s.kind in kinds and s.start <= line <= (s.name_line or s.start)]
    if own:
        return max(own, key=lambda s: s.start)
    later = [s for s in symbols if s.kind in kinds and s.start > line]
    return min(later, key=lambda s: s.start) if later else None


def _containing(symbols: list[RawSymbol], line: int) -> RawSymbol | None:
    funcs = [s for s in symbols if s.kind in ("function", "method") and s.start <= line <= s.end]
    return max(funcs, key=lambda s: s.start) if funcs else None


# ---- Python ------------------------------------------------------------------------

_PY_DECORATOR = re.compile(r"^[ \t]*@(\w+)\.(" + _HTTP + r"|route|api_route)\(\s*(['\"])",
                           re.MULTILINE)
_PY_ROUTER_PREFIX = re.compile(r"^[ \t]*(\w+)\s*=\s*(?:\w+\.)?(?:APIRouter|Blueprint)\("
                               r"[^)]*?(?:prefix|url_prefix)\s*=\s*(['\"])([^'\"]*)\2",
                               re.MULTILINE)
_PY_METHODS = re.compile(r"methods\s*=\s*[\[(]([^\])]*)[\])]")


def _python(text: str, symbols: list[RawSymbol]) -> list[RawRoute]:
    prefixes = {m.group(1): m.group(3) for m in _PY_ROUTER_PREFIX.finditer(text)}
    routes: list[RawRoute] = []
    for m in _PY_DECORATOR.finditer(text):
        path = _read_string(text, m.start(3))
        if path is None:
            continue
        line = _line_of(text, m.start())
        verb = m.group(2)
        if verb in ("route", "api_route"):
            close = text.find(")\n", m.end())
            args = text[m.end():close if close != -1 else m.end() + 300]
            found = _PY_METHODS.search(args)
            verbs = re.findall(r"['\"](\w+)['\"]", found.group(1)) if found else ["GET"]
        else:
            verbs = [verb]
        handler = _annotated(symbols, line, ("function", "method"))
        for one in verbs:
            routes.append(RawRoute(one.upper(), join_path(prefixes.get(m.group(1), ""), path),
                                   line, handler.qualname if handler else None))
    return routes


# ---- JavaScript / TypeScript -------------------------------------------------------

_JS_CALL = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*(" + _HTTP + r"|all)\s*\(\s*(['\"`])")


def _javascript(text: str, symbols: list[RawSymbol], language: str) -> list[RawRoute]:
    masked = mask(text, language)
    routes: list[RawRoute] = []
    for m in _JS_CALL.finditer(masked):
        path = _read_string(text, m.start(3))
        if path is None or not path.startswith("/"):
            continue
        line = _line_of(text, m.start())
        handler = _containing(symbols, line)
        close = match_close(masked, masked.rfind("(", 0, m.end()), "(", ")")
        routes.append(RawRoute(m.group(2).upper(), path, line,
                               handler.qualname if handler else None, m.group(1),
                               _line_of(text, close)))
    return routes


_JS_USE = re.compile(r"\b(\w+)\s*\.\s*use\s*\(\s*(['\"`])([^'\"`]+)\2\s*,\s*([A-Za-z_$][\w$]*)"
                     r"\s*\)")
_JS_IMPORT = re.compile(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*require\(\s*['\"]"
                        r"(\.[^'\"]+)['\"]\s*\)|import\s+([A-Za-z_$][\w$]*)\s+from\s+['\"]"
                        r"(\.[^'\"]+)['\"]")


def express_mounts(text: str) -> list[tuple[str, str]]:
    """(prefix, relative module) pairs for `app.use("/prefix", router)` where `router`
    was imported from a relative module in the same file."""
    imports: dict[str, str] = {}
    for m in _JS_IMPORT.finditer(text):
        name, module = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        imports[name] = module
    return [(m.group(3), imports[m.group(4)]) for m in _JS_USE.finditer(text)
            if m.group(4) in imports]


# ---- Java (Spring) -----------------------------------------------------------------

_SPRING = re.compile(r"@(Get|Post|Put|Delete|Patch|Request)Mapping\b(\s*\(([^)]*)\))?")
_SPRING_PATH = re.compile(r"(?:^|\b(?:value|path)\s*=\s*\{?\s*)\"([^\"]*)\"")
_SPRING_METHOD = re.compile(r"RequestMethod\.(\w+)")


def _java(text: str, symbols: list[RawSymbol]) -> list[RawRoute]:
    masked = mask(text, "java")
    prefixes: dict[str, str] = {}
    pending: list[tuple[int, str, str]] = []
    for m in _SPRING.finditer(masked):
        args = text[m.start(3):m.end(3)].strip() if m.group(3) is not None else ""
        found = _SPRING_PATH.search(args)
        path = found.group(1) if found else ""
        line = _line_of(text, m.start())
        target = _annotated(symbols, line, ("class", "method"))
        if target is None:
            continue
        if target.kind == "class":
            prefixes[target.qualname] = path
            continue
        verb = m.group(1)
        if verb == "Request":
            method = _SPRING_METHOD.search(args)
            verb = method.group(1) if method else "GET"
        pending.append((line, verb.upper(), path))
    routes = []
    for line, verb, path in pending:
        handler = _annotated(symbols, line, ("method",))
        owner = handler.qualname.rsplit(".", 1)[0] if handler and "." in handler.qualname else ""
        routes.append(RawRoute(verb, join_path(prefixes.get(owner, ""), path), line,
                               handler.qualname if handler else None))
    return routes


# ---- C# (ASP.NET Core) -------------------------------------------------------------

_CS_ATTR = re.compile(r"\[\s*(Http(Get|Post|Put|Delete|Patch)|Route)\s*(\(\s*\"([^\"]*)\"[^)]*\))?"
                      r"\s*\]")
_CS_MAP = re.compile(r"\b\w+\s*\.\s*Map(Get|Post|Put|Delete|Patch)\s*\(\s*(\")")


def _csharp(text: str, symbols: list[RawSymbol]) -> list[RawRoute]:
    masked = mask(text, "csharp")
    class_routes: dict[str, str] = {}
    method_routes: dict[str, str] = {}
    verbs: list[tuple[int, str, str | None]] = []
    for m in _CS_ATTR.finditer(masked):
        path = (text[m.start(4):m.end(4)] if m.group(4) is not None else None)
        line = _line_of(text, m.start())
        target = _annotated(symbols, line, ("class", "method"))
        if target is None:
            continue
        if m.group(1) == "Route":
            routes_map = class_routes if target.kind == "class" else method_routes
            routes_map[target.qualname] = path or ""
        elif target.kind == "method":
            verbs.append((line, m.group(2).upper(), path))
    routes: list[RawRoute] = []
    for line, verb, path in verbs:
        handler = _annotated(symbols, line, ("method",))
        if handler is None:
            continue
        owner = handler.qualname.rsplit(".", 1)[0] if "." in handler.qualname else ""
        prefix = class_routes.get(owner, "").replace(
            "[controller]", owner.rsplit(".", 1)[-1].removesuffix("Controller"))
        sub = path if path is not None else method_routes.get(handler.qualname, "")
        full = sub if sub.startswith(("/", "~/")) else join_path(prefix, sub)
        routes.append(RawRoute(verb, join_path("", full.lstrip("~")), line, handler.qualname))
    for m in _CS_MAP.finditer(masked):
        path = _read_string(text, m.start(2))
        if path is None:
            continue
        line = _line_of(text, m.start())
        handler = _containing(symbols, line)
        close = match_close(masked, masked.rfind("(", 0, m.start(2)), "(", ")")
        routes.append(RawRoute(m.group(1).upper(), join_path("", path), line,
                               handler.qualname if handler else None, None,
                               _line_of(text, close)))
    return routes


def extract(language: str, text: str, symbols: list[RawSymbol]) -> list[RawRoute]:
    if language == "python":
        return _python(text, symbols)
    if language in ("javascript", "typescript"):
        return _javascript(text, symbols, language)
    if language == "java":
        return _java(text, symbols)
    if language == "csharp":
        return _csharp(text, symbols)
    return []
