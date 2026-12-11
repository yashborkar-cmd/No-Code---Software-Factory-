"""Parse JUnit XML (pytest, jest-junit, Surefire, dotnet JUnit logger) into counts and
`TestFailure`s. Counts come from the test cases, not from suite attributes."""

from __future__ import annotations

import contextlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from factory.core.errors import SandboxError
from factory.core.redaction import redact
from factory.sandbox.fingerprint import fingerprint
from factory.schemas.reports import TestFailure

MAX_XML_BYTES = 20 * 1024 * 1024
TRACE_LINES = 30
MESSAGE_CHARS = 500
CONTAINER_ROOTS = ("/work/", "/app/")

CaseStatus = Literal["pass", "fail", "error", "skipped"]

# (pattern, prefer_last). Groups: file, line.
_LOCATIONS: list[tuple[re.Pattern[str], bool]] = [
    (re.compile(r"^(?P<file>[^\s:]+\.py):(?P<line>\d+): ", re.MULTILINE), True),
    (re.compile(r'File "(?P<file>[^"]+\.py)", line (?P<line>\d+)'), True),
    (re.compile(r" in (?P<file>\S+\.cs):line (?P<line>\d+)"), False),
    (re.compile(r"(?P<file>[^\s(\[\]]+\.(?:cs|fs|vb))\((?P<line>\d+),\d+\): error"), False),
    (re.compile(r"(?P<file>[^\s\[\]]+\.(?:java|kt)):\[(?P<line>\d+),\d+\]"), False),
    (re.compile(r"\((?P<file>[\w$]+\.(?:java|kt)):(?P<line>\d+)\)"), False),
    (re.compile(r"\(?(?P<file>[^\s()]+\.[cm]?[jt]sx?):(?P<line>\d+):\d+\)?"), False),
]


@dataclass
class Counts:
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    duration_s: float = 0.0

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.errors + self.skipped


@dataclass(frozen=True)
class CaseResult:
    test_id: str
    status: CaseStatus


@dataclass
class JUnitResult:
    counts: Counts = field(default_factory=Counts)
    failures: list[TestFailure] = field(default_factory=list)
    cases: list[CaseResult] = field(default_factory=list)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _test_id(case: ET.Element) -> str:
    name = (case.get("name") or "").strip()
    classname = (case.get("classname") or "").strip()
    if not classname or classname == name or classname.endswith(name):
        return name or classname or "unnamed"
    return f"{classname}::{name}"


def _short_name(test_id: str) -> str:
    return re.split(r"::|\.", test_id)[-1].split("[")[0].strip()


def _relative(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    for root in CONTAINER_ROOTS:
        if path.startswith(root):
            return path[len(root):]
    return path


def _line_of(text: str, index: int) -> str:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    return text[start:] if end == -1 else text[start:end]


def locate(trace: str, test_id: str) -> tuple[str | None, int | None]:
    """Best-guess file and line of a failure from its trace."""
    short = _short_name(test_id)
    for pattern, prefer_last in _LOCATIONS:
        matches = list(pattern.finditer(trace))
        if not matches:
            continue
        own = [m for m in matches if short and short in _line_of(trace, m.start())]
        chosen = (own or matches)[-1 if prefer_last else 0]
        return _relative(chosen.group("file")), int(chosen.group("line"))
    return None, None


def _clean(text: str) -> str:
    return redact(text, "file").text


def _failure(case: ET.Element, test_id: str, node: ET.Element) -> TestFailure:
    body = (node.text or "").replace("\r\n", "\n").strip("\n")
    message = (node.get("message") or "").replace("\r\n", "\n").strip()
    if not message:
        message = next((line.strip() for line in body.splitlines() if line.strip()),
                       node.get("type") or _local(node.tag))
    message = message.splitlines()[0] if message else ""
    file, line = locate(body, test_id)
    if file is None and case.get("file"):
        file = _relative(case.get("file") or "")
        line = int(case.get("line")) if (case.get("line") or "").isdigit() else None
    tail = "\n".join(body.splitlines()[-TRACE_LINES:])
    return TestFailure(test_id=test_id, file=file, line=line,
                       message=_clean(message[:MESSAGE_CHARS]), trace_tail=_clean(tail),
                       fingerprint=fingerprint(test_id, message))


def _read(path: Path) -> ET.Element:
    try:
        if path.stat().st_size > MAX_XML_BYTES:
            raise SandboxError(f"JUnit file too large: {path.name}")
        # expat in Python 3.11+ never resolves external entities.
        return ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise SandboxError(f"cannot parse JUnit XML {path.name}: {exc}") from exc


def parse_results(paths: Iterable[Path]) -> JUnitResult:
    result = JUnitResult()
    for path in paths:
        root = _read(Path(path))
        for case in root.iter():
            if _local(case.tag) != "testcase":
                continue
            test_id = _test_id(case)
            with contextlib.suppress(ValueError):
                result.counts.duration_s += float(case.get("time") or 0)
            children = {_local(child.tag): child for child in case}
            status: CaseStatus
            if "error" in children:
                status = "error"
                result.counts.errors += 1
                result.failures.append(_failure(case, test_id, children["error"]))
            elif "failure" in children:
                status = "fail"
                result.counts.failed += 1
                result.failures.append(_failure(case, test_id, children["failure"]))
            elif "skipped" in children:
                status = "skipped"
                result.counts.skipped += 1
            else:
                status = "pass"
                result.counts.passed += 1
            result.cases.append(CaseResult(test_id, status))
    result.counts.duration_s = round(result.counts.duration_s, 6)
    return result


def parse(paths: Iterable[Path]) -> tuple[Counts, list[TestFailure]]:
    """Counts and failures from one or more JUnit XML files."""
    result = parse_results(paths)
    return result.counts, result.failures
