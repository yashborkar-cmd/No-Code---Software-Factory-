"""Code index: classes, functions, methods and HTTP routes of every source file.

Stored as JSON at `workspaces/<project_id>/index/<fingerprint>.json`. `locate` is the
context locator agents rely on (M04 imports it): it ranks symbols by keyword overlap
with names, paths and route paths, and by the frames of a traceback. Text that leaves
the index for a prompt (signatures, snippets) is redacted.
"""

from __future__ import annotations

import logging
import posixpath
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from factory.core.paths import safe_join
from factory.core.redaction import redact
from factory.onboarding import parsers, routes
from factory.onboarding.files import ANALYSIS_SKIP_DIRS, read_text, walk

log = logging.getLogger(__name__)

MAX_INDEX_FILE_BYTES = 200 * 1024
MAX_INDEX_FILES = 5000
SNIPPET_CONTEXT = 3
SNIPPET_MAX_LINES = 120


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Symbol(_Model):
    kind: Literal["class", "function", "method", "route"]
    name: str
    qualname: str
    path: str
    start: int
    end: int
    signature: str


class Route(_Model):
    method: str
    path: str
    file: str
    line: int
    handler: str | None


class IndexedFile(_Model):
    path: str
    language: str
    lines: int


class CodeIndex(_Model):
    fingerprint: str
    backend: Literal["treesitter", "fallback"]
    root: str
    files: list[IndexedFile]
    symbols: list[Symbol]
    routes: list[Route]
    skipped: list[str] = []          # files too large or unreadable


class CodeRef(_Model):
    path: str
    symbol: str
    start: int
    end: int
    root: str = ""                   # the indexed workspace; lets `read_snippet(ref)` work


# ---- build -------------------------------------------------------------------------


def _clean_signature(signature: str) -> str:
    return redact(signature, "file").text


def build_index(base: Path, fingerprint: str, *, backend: str | None = None) -> CodeIndex:
    """Index every source file under `base` (generated folders and files over 200 KB are
    skipped). `backend="fallback"` forces the fallback parsers."""
    base = Path(base)
    chosen = parsers.backend_name(backend)
    files: list[IndexedFile] = []
    symbols: list[Symbol] = []
    found_routes: list[Route] = []
    skipped: list[str] = []
    mounts: list[tuple[str, str, str]] = []   # (prefix, module, importing file)
    call_routes: list[tuple[str, routes.RawRoute]] = []
    for entry in walk(base, skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=True):
        language = parsers.language_for(entry.relative)
        if language is None:
            continue
        if entry.size > MAX_INDEX_FILE_BYTES or len(files) >= MAX_INDEX_FILES:
            skipped.append(entry.relative)
            continue
        text = read_text(base / entry.relative)
        try:
            raw = parsers.parse(language, text, chosen)
        except Exception as exc:  # a parser bug must not stop onboarding; record it
            log.warning("parse failed for %s: %s", entry.relative, type(exc).__name__)
            skipped.append(entry.relative)
            continue
        files.append(IndexedFile(path=entry.relative, language=language,
                                 lines=text.count("\n") + 1))
        symbols += [Symbol(kind=s.kind, name=s.name, qualname=s.qualname, path=entry.relative,
                           start=s.start, end=s.end, signature=_clean_signature(s.signature))
                    for s in raw]
        for route in routes.extract(language, text, raw):
            if route.receiver is not None and route.handler is None:
                call_routes.append((entry.relative, route))
            else:
                found_routes.append(Route(method=route.method, path=route.path,
                                          file=entry.relative, line=route.line,
                                          handler=route.handler))
        if language in ("javascript", "typescript"):
            mounts += [(prefix, module, entry.relative)
                       for prefix, module in routes.express_mounts(text)]
    prefixes = _mount_prefixes(mounts, {f.path for f in files})
    for path, route in call_routes:
        prefix = prefixes.get(path, "") if route.receiver != "app" else ""
        full = routes.join_path(prefix, route.path) if prefix else route.path
        found_routes.append(Route(method=route.method, path=full, file=path, line=route.line,
                                  handler=None))
        symbols.append(Symbol(kind="route", name=f"{route.method} {full}",
                              qualname=f"{route.method} {full}", path=path, start=route.line,
                              end=max(route.end, route.line),
                              signature=f"{route.receiver}.{route.method.lower()}({full!r})"))
    symbols.sort(key=lambda s: (s.path, s.start, s.end))
    return CodeIndex(fingerprint=fingerprint, backend=chosen, root=str(base.resolve()),
                     files=files, symbols=symbols, routes=found_routes, skipped=skipped)


def _mount_prefixes(mounts: list[tuple[str, str, str]], known: set[str]) -> dict[str, str]:
    """Express `app.use("/orders", require("./routes/orders"))` -> {file: "/orders"}."""
    result: dict[str, str] = {}
    for prefix, module, importer in mounts:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(importer), module))
        for candidate in (target, *(target + ext for ext in (".js", ".ts", ".mjs", ".cjs")),
                          target + "/index.js", target + "/index.ts"):
            if candidate in known:
                result[candidate] = prefix
                break
    return result


# ---- storage -----------------------------------------------------------------------


def index_path(project_dir: Path, fingerprint: str) -> Path:
    """`<workspaces>/<project_id>/index/<fingerprint>.json`."""
    return safe_join(project_dir, f"index/{re.sub(r'[^A-Za-z0-9_-]', '_', fingerprint)}.json")


def save_index(index: CodeIndex, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(index.model_dump_json(), encoding="utf-8", newline="\n")
    tmp.replace(path)
    return path


def load_index(path: Path | str) -> CodeIndex:
    return CodeIndex.model_validate_json(Path(path).read_text(encoding="utf-8"))


# ---- locate ------------------------------------------------------------------------

_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "it", "with",
         "when", "not", "be", "by", "at", "as", "from", "get", "set", "self", "this", "py",
         "js", "ts", "java", "cs", "src", "app", "main", "index"}


def tokens(text: str) -> set[str]:
    """Lower-case word pieces: `calculateBalance` and `calculate_balance` both give
    {calculate, balance}; plural `s` is dropped so `leaves` also matches `leave`."""
    found: set[str] = set()
    for word in re.findall(r"[A-Za-z0-9]+", text):
        for piece in _CAMEL.findall(word) or [word]:
            piece = piece.lower()
            if len(piece) < 2 or piece in _STOP:
                continue
            found.add(piece)
            if len(piece) > 3 and piece.endswith("s"):
                found.add(piece[:-1])
            if len(piece) > 4 and piece.endswith("ies"):
                found.add(piece[:-3] + "y")
    return found


_FRAMES = [
    re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)'),                       # Python
    re.compile(r"at (?:.*? \()?(?P<file>(?:[A-Za-z]:)?[^\s():]+\.[cm]?[jt]sx?):"
               r"(?P<line>\d+)(?::\d+)?\)?"),                                         # Node
    re.compile(r"at [\w.$<>]+\((?P<file>[\w$]+\.java):(?P<line>\d+)\)"),              # Java
    re.compile(r" in (?P<file>(?:[A-Za-z]:)?[^\s:]+\.cs):line (?P<line>\d+)"),         # C#
]


def _frames(traceback: str) -> list[tuple[str, int]]:
    found: list[tuple[int, str, int]] = []
    for pattern in _FRAMES:
        for m in pattern.finditer(traceback):
            file = re.sub(r"/+", "/", m.group("file").replace("\\", "/"))
            found.append((m.start(), file, int(m.group("line"))))
    return [(f, n) for _, f, n in sorted(found)]


def _match_file(frame_file: str, paths: list[str]) -> str | None:
    frame_file = frame_file.lstrip("./")
    best = None
    for path in paths:
        matches = frame_file == path or frame_file.endswith("/" + path) or (
            "/" not in frame_file and path.rsplit("/", 1)[-1] == frame_file)
        if matches and (best is None or len(path) > len(best)):
            best = path
    return best


def _innermost(index: CodeIndex, path: str, line: int) -> Symbol | None:
    hits = [s for s in index.symbols if s.path == path and s.start <= line <= s.end]
    return min(hits, key=lambda s: s.end - s.start) if hits else None


def _python_order(traceback: str) -> bool:
    """Python prints the innermost frame last; Node, Java and C# print it first."""
    return "Traceback (most recent call last)" in traceback or 'File "' in traceback


def locate(index: CodeIndex, query_terms: list[str] | str, traceback: str | None = None,
           limit: int = 5) -> list[CodeRef]:
    """The symbols most relevant to the query and traceback, best first."""
    terms = tokens(" ".join(query_terms) if isinstance(query_terms, list) else query_terms)
    scores: dict[int, float] = {}
    route_tokens: dict[tuple[str, str | None], set[str]] = {}
    for route in index.routes:
        route_tokens.setdefault((route.file, route.handler), set()).update(
            tokens(route.path) | {route.method.lower()})
    for i, symbol in enumerate(index.symbols):
        if not terms:
            break
        name = tokens(symbol.name)
        score = 3.0 * len(terms & name)
        if name and name <= terms:
            score += 2.0
        score += 1.0 * len(terms & (tokens(symbol.qualname) - name))
        score += 0.5 * len(terms & tokens(symbol.path))
        handler_key = (symbol.path, symbol.qualname if symbol.kind != "route" else None)
        score += 2.0 * len(terms & route_tokens.get(handler_key, set()))
        if symbol.kind == "route":
            score += 2.0 * len(terms & tokens(symbol.name))
        if symbol.kind == "class":
            score *= 0.8   # prefer the function that does the work
        if score > 0:
            scores[i] = score
    if traceback:
        frames = _frames(traceback)
        if _python_order(traceback):
            frames = list(reversed(frames))
        paths = [f.path for f in index.files]
        position = {id(s): i for i, s in enumerate(index.symbols)}
        for rank, (frame_file, line) in enumerate(frames):
            path = _match_file(frame_file, paths)
            symbol = _innermost(index, path, line) if path else None
            if symbol is not None:
                i = position[id(symbol)]
                scores[i] = scores.get(i, 0.0) + max(10.0 - 2.0 * rank, 4.0)
    ranked = sorted(scores, key=lambda i: (-scores[i], index.symbols[i].path,
                                           index.symbols[i].start))
    return [CodeRef(path=index.symbols[i].path, symbol=index.symbols[i].qualname,
                    start=index.symbols[i].start, end=index.symbols[i].end, root=index.root)
            for i in ranked[:limit]]


def read_snippet(ref: CodeRef, root: Path | str | None = None, *,
                 context: int = SNIPPET_CONTEXT, mapping: dict[str, str] | None = None) -> str:
    """The referenced code with `context` lines around it, numbered and redacted.

    `mapping` (one per run) keeps placeholders stable across snippets."""
    base = Path(root or ref.root)
    if not str(base):
        raise ValueError("read_snippet needs the workspace root")
    path = safe_join(base, ref.path)
    lines = read_text(path).splitlines()
    first = max(1, ref.start - context)
    last = min(len(lines), ref.end + context, first + SNIPPET_MAX_LINES - 1)
    body = "\n".join(f"{n:>5} | {lines[n - 1]}" for n in range(first, last + 1))
    cleaned = redact(body, "file", path=ref.path, mapping=mapping).text
    return f"# {ref.path}:{first}-{last} ({ref.symbol})\n{cleaned}"
