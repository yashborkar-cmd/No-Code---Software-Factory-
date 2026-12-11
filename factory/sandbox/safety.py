"""Static safety scan of changed files before anything runs.

Blocking patterns per language (shelling out, dynamic evaluation, unsafe deserialisation),
hard-coded secrets (through `factory.core.redaction`, the single detector) and absolute
paths outside the project. Results feed the Code Reviewer and the "unsafe" label.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from factory.core.errors import PathViolation
from factory.core.paths import safe_join
from factory.core.redaction import scan as scan_secrets
from factory.schemas.reports import ReviewIssue

MAX_FILE_BYTES = 512 * 1024

Severity = Literal["blocking", "major", "minor"]


@dataclass(frozen=True)
class Rule:
    id: str
    pattern: re.Pattern[str]
    message: str
    severity: Severity = "blocking"


def _rule(rule_id: str, regex: str, message: str, severity: Severity = "blocking",
          flags: int = 0) -> Rule:
    return Rule(rule_id, re.compile(regex, flags), message, severity)


_NOT_ATTR = r"(?<![\w.$])"  # not part of a longer name or an attribute access

RULES: dict[str, list[Rule]] = {
    "python": [
        _rule("py_os_system", r"\bos\.system\s*\(", "os.system runs a shell command"),
        _rule("py_os_popen", r"\bos\.popen\s*\(", "os.popen runs a shell command"),
        _rule("py_shell_true", r"\bsubprocess\.\w+\s*\([^)]*\bshell\s*=\s*True",
              "subprocess with shell=True", flags=re.DOTALL),
        _rule("py_eval", _NOT_ATTR + r"eval\s*\(", "eval of dynamic code"),
        _rule("py_exec", _NOT_ATTR + r"exec\s*\(", "exec of dynamic code"),
        _rule("py_pickle", r"\b(?:c?pickle|dill|marshal)\.loads?\s*\(",
              "unpickling data can run arbitrary code"),
    ],
    "node": [
        _rule("node_child_process",
              r"""(?:require\s*\(\s*|from\s+|import\s*\(\s*)['"](?:node:)?child_process['"]""",
              "child_process runs shell commands"),
        _rule("node_eval", _NOT_ATTR + r"eval\s*\(", "eval of dynamic code"),
        _rule("node_new_function", r"\bnew\s+Function\s*\(", "new Function compiles code"),
    ],
    "java": [
        _rule("java_runtime_exec", r"\bRuntime\s*\.\s*getRuntime\s*\(\s*\)\s*\.\s*exec\s*\(",
              "Runtime.exec runs a process"),
        _rule("java_process_builder", r"\bnew\s+ProcessBuilder\s*\(",
              "ProcessBuilder runs a process"),
    ],
    "csharp": [
        _rule("cs_process_start", r"\bProcess\s*\.\s*Start\s*\(", "Process.Start runs a process"),
    ],
}

ABSOLUTE_PATH = _rule(
    "absolute_path",
    r"""["'](?:/(?:etc|root|home|usr|var|proc|sys|dev|bin|sbin|boot|opt|Users|private)/"""
    r"""[^"'\s]*|[A-Za-z]:\\\\?[^"'\s]*)["']""",
    "absolute path outside the project", severity="major")

EXTENSIONS = {
    ".py": "python", ".pyw": "python",
    ".js": "node", ".mjs": "node", ".cjs": "node", ".jsx": "node", ".ts": "node",
    ".tsx": "node", ".mts": "node", ".cts": "node",
    ".java": "java", ".kt": "java",
    ".cs": "csharp",
}


def language_of(path: str, default: str | None = None) -> str | None:
    return EXTENSIONS.get(Path(path).suffix.lower(), default)


def _line_at(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def scan_text(text: str, path: str, language: str | None) -> list[ReviewIssue]:
    issues: list[ReviewIssue] = []
    rules = [*RULES.get(language or "", []), ABSOLUTE_PATH] if language else []
    for rule in rules:
        for match in rule.pattern.finditer(text):
            issues.append(ReviewIssue(
                severity=rule.severity, category=rule.id, file=path,
                line=_line_at(text, match.start()), message=rule.message, source="static"))
    for finding in scan_secrets(text, "file", path):
        issues.append(ReviewIssue(
            severity="blocking", category="secret", file=path, line=finding.line,
            message=f"hard-coded secret ({finding.kind.value}, {finding.fingerprint})",
            source="static"))
    return sorted(issues, key=lambda i: (i.line or 0, i.category))


def scan(workspace: Path, language: str | None, changed_files: list[str]) -> list[ReviewIssue]:
    """Scan `changed_files` (relative to `workspace`). The language of each file comes from
    its extension; `language` is used for files without a known extension. A path that
    leaves the workspace is itself a blocking issue."""
    issues: list[ReviewIssue] = []
    for relative in changed_files:
        try:
            path = safe_join(workspace, relative)
        except PathViolation:
            issues.append(ReviewIssue(severity="blocking", category="path_escape",
                                      file=relative, line=None,
                                      message="changed file path leaves the workspace",
                                      source="static"))
            continue
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            continue
        raw = path.read_bytes()
        if b"\x00" in raw[:8192]:
            continue
        text = raw.decode("utf-8", errors="replace")
        display = relative.replace("\\", "/")
        issues.extend(scan_text(text, display, language_of(relative, language)))
    return issues
