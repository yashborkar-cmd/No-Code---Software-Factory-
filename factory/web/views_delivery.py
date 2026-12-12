"""View model for the delivery page: labels, criteria table, assumptions, diff, files."""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from factory.schemas.project import Project
from factory.schemas.runs import Delivery, Run
from factory.storage.db import str_to_dt
from factory.web import queries
from factory.web.deps import Ctx

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
             ".pytest_cache", ".mypy_cache", ".ruff_cache"}
MAX_DIFF_FILES = 40
MAX_FILE_BYTES = 200_000
ROW_RE = re.compile(r"^\|\s*(?P<c>[^|]+?)\s*\|\s*(?P<r>[^|]+?)\s*\|$")
# the M07 report has four columns: Criterion | Text | Tests | Result
ROW4_RE = re.compile(r"^\|\s*(?P<c>[^|]+?)\s*\|\s*(?P<t>[^|]+?)\s*\|[^|]*\|\s*(?P<r>[^|]+?)\s*\|$")


@dataclass
class FileDiff:
    path: str
    status: str                 # added, modified, deleted, binary
    html: str = ""


@dataclass
class DeliveryView:
    run: Run
    delivery: Delivery | None
    preview_url: str | None = None
    preview_expires: datetime | None = None
    preview_status: str | None = None
    criteria: list[tuple[str, str]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    report_text: str = ""
    diffs: list[FileDiff] = field(default_factory=list)
    diff_note: str = ""
    has_zip: bool = False
    has_report: bool = False
    masked: dict[str, int] = field(default_factory=dict)
    reduced_isolation: bool = False
    project: Project | None = None
    pending_actions: set[str] = field(default_factory=set)   # push_branch / write_back queued

    @property
    def unsafe(self) -> bool:
        return bool(self.delivery and any(lb.value == "unsafe" for lb in self.delivery.labels))

    @property
    def masked_total(self) -> int:
        return sum(self.masked.values())

    @property
    def masked_title(self) -> str:
        return ", ".join(f"{kind}: {n}" for kind, n in sorted(self.masked.items()))


def safe_file(ctx: Ctx, stored: str | None) -> Path | None:
    """A file recorded on a delivery, only when it lies inside the factory data folder."""
    if not stored:
        return None
    try:
        path = Path(stored).resolve(strict=True)
        root = Path(ctx.settings.factory_data_dir).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return path if path.is_file() and path.is_relative_to(root) else None


def parse_report(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Criteria rows and assumptions from the Markdown report (tolerant of other text)."""
    criteria: list[tuple[str, str]] = []
    assumptions: list[str] = []
    in_assumptions = False
    for line in text.splitlines():
        stripped = line.strip()
        four = ROW4_RE.match(stripped)
        match = four or ROW_RE.match(stripped)
        if match and not set(match["c"]) <= {"-", " ", ":"} and match["c"].lower() != "criterion":
            label = f"{match['c']}: {four['t']}" if four else match["c"]
            criteria.append((label, match["r"]))
        if stripped.lstrip("# ").lower().startswith("assumptions"):
            in_assumptions = True
            continue
        if in_assumptions:
            if stripped.startswith("- "):
                assumptions.append(stripped[2:])
            elif stripped:
                in_assumptions = False
    return criteria, assumptions


def _files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            if name.startswith(".env"):
                continue
            path = Path(folder) / name
            found[path.relative_to(root).as_posix()] = path
    return found


def _read(path: Path | None) -> str | None:
    """Text of a file, or None when missing; raises UnicodeDecodeError for binary."""
    if path is None:
        return None
    if path.stat().st_size > MAX_FILE_BYTES:
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "too large")
    return path.read_bytes().decode("utf-8")


def changed_files(base: Path, main: Path) -> tuple[list[FileDiff], int]:
    """Diffs of files that differ between the project's base copy and the run's result."""
    before, after = _files(base) if base.is_dir() else {}, _files(main)
    differ = difflib.HtmlDiff(tabsize=4, wrapcolumn=100)      # one instance: unique anchor ids
    diffs: list[FileDiff] = []
    total = 0
    for rel in sorted(set(before) | set(after)):
        try:
            old, new = _read(before.get(rel)), _read(after.get(rel))
        except UnicodeDecodeError:
            if (before.get(rel) and after.get(rel)
                    and before[rel].read_bytes() == after[rel].read_bytes()):
                continue
            total += 1
            if len(diffs) < MAX_DIFF_FILES:
                diffs.append(FileDiff(rel, "binary"))
            continue
        if old == new:
            continue
        total += 1
        if len(diffs) >= MAX_DIFF_FILES:
            continue
        table = differ.make_table(
            (old or "").splitlines(), (new or "").splitlines(), "before", "after",
            context=True, numlines=3)
        status = "added" if old is None else "deleted" if new is None else "modified"
        diffs.append(FileDiff(rel, status, table))
    return diffs, total


def pending_actions(ctx: Ctx, run_id: str) -> set[str]:
    """Outward actions already requested for this run and not yet finished."""
    return {j.kind.value for j in ctx.jobs.list()
            if j.kind.value in ("push_branch", "write_back") and j.status in ("queued", "running")
            and j.payload.get("run_id") == run_id}


def build_delivery(ctx: Ctx, run_id: str) -> DeliveryView | None:
    run = ctx.runs.get(run_id)
    if run is None:
        return None
    delivery = ctx.deliveries.get(run_id)
    view = DeliveryView(run=run, delivery=delivery, project=ctx.projects.get(run.project_id),
                        pending_actions=pending_actions(ctx, run_id),
                        masked=queries.redaction_counts(ctx.conn, run.project_id, run_id),
                        reduced_isolation=queries.reduced_isolation(ctx.conn, run.project_id,
                                                                    run_id))
    if delivery is None:
        return view
    preview = queries.preview_for_run(ctx.conn, run_id)
    view.preview_url = delivery.preview_url or (preview or {}).get("url")
    if preview:
        view.preview_expires = str_to_dt(preview["expires_at"])
        view.preview_status = preview["status"]
    report = safe_file(ctx, delivery.report_path)
    view.has_report = report is not None
    view.has_zip = safe_file(ctx, delivery.zip_path) is not None
    if report is not None:
        view.report_text = report.read_text(encoding="utf-8", errors="replace")
        view.criteria, view.assumptions = parse_report(view.report_text)
    try:
        from factory.core.paths import workspace_dir

        root = ctx.settings.factory_workspaces_dir
        main = workspace_dir(run.project_id, run_id, root=root) / "main"
        base = workspace_dir(run.project_id, root=root) / "base"
    except Exception:                                           # unsafe ids: show no diff
        main = base = Path("")
    if main.is_dir():
        view.diffs, total = changed_files(base, main)
        if total > len(view.diffs):
            view.diff_note = f"Showing {len(view.diffs)} of {total} changed files."
    else:
        view.diff_note = "The run workspace is no longer available, so there is no diff."
    return view
