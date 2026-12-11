"""Strategy comparison view model (flag `strategy_comparison`).

Reads a results file written by M08 (`data/benchmarks/<timestamp>.json`):

    {"created_at": "...", "provider": "mock", "preset": "balanced",
     "results": [{"task": "bug-fix", "strategy": "parallel", "calls": 9, "retries": 1,
                  "wall_time_s": 41.2, "pass_rate": 1.0, "status": "done",
                  "agents_run": ["developer"], "agents_skipped": ["architect"],
                  "measured":  {"tokens_in": 1200, "tokens_out": 800, "cost_usd": 0.01},
                  "estimated": {"tokens_in": 1100, "tokens_out": 700}}]}

Measured (provider-reported) and estimated figures live in separate fields and are never
added together or ranked against each other. A flat form (`tokens_in`, `tokens_out`,
`tokens_source`, `cost_usd`) is read too.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STRATEGIES = ("sequential", "adaptive", "parallel")
FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.json$")


@dataclass
class Cell:
    task: str
    strategy: str
    calls: int | None
    tokens_in: int | None
    tokens_out: int | None
    basis: str                      # "measured", "estimated" or "unknown"
    cost: float | None
    wall_s: float | None
    retries: int | None
    pass_rate: float | None
    status: str
    agents_run: list[str]
    agents_skipped: list[str]


@dataclass
class Summary:
    strategy: str
    tasks: int = 0
    calls: int | None = 0
    wall_s: float | None = 0.0
    pass_rate: float | None = None
    retries: int | None = 0
    cost: float | None = 0.0
    tokens: dict[str, dict[str, int]] = field(default_factory=dict)   # basis -> in/out/tasks
    best: bool = False


@dataclass
class Comparison:
    files: list[str]
    selected: str | None
    meta: dict[str, Any] = field(default_factory=dict)
    tasks: list[str] = field(default_factory=list)
    cells: dict[tuple[str, str], Cell] = field(default_factory=dict)
    summaries: list[Summary] = field(default_factory=list)
    mixed_bases: bool = False
    comparable: bool = False
    error: str = ""


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _int(value: Any) -> int | None:
    number = _num(value)
    return None if number is None else int(number)


def parse_cell(raw: dict[str, Any]) -> Cell:
    measured, estimated = raw.get("measured") or {}, raw.get("estimated") or {}
    tin = tout = None
    basis, cost = "unknown", None
    if _int(measured.get("tokens_in")) is not None or _int(measured.get("tokens_out")) is not None:
        basis, tin, tout = "measured", _int(measured.get("tokens_in")), _int(measured.get("tokens_out"))
        cost = _num(measured.get("cost_usd"))
    elif _int(estimated.get("tokens_in")) is not None or _int(estimated.get("tokens_out")) is not None:
        basis, tin, tout = "estimated", _int(estimated.get("tokens_in")), _int(estimated.get("tokens_out"))
    elif _int(raw.get("tokens_in")) is not None or _int(raw.get("tokens_out")) is not None:
        basis = "measured" if raw.get("tokens_source") == "provider" else (
            "estimated" if raw.get("tokens_source") == "estimated" else "unknown")
        tin, tout = _int(raw.get("tokens_in")), _int(raw.get("tokens_out"))
        cost = _num(raw.get("cost_usd")) if basis == "measured" else None
    return Cell(
        task=str(raw.get("task", "?")), strategy=str(raw.get("strategy", "?")),
        calls=_int(raw.get("calls")), tokens_in=tin, tokens_out=tout, basis=basis, cost=cost,
        wall_s=_num(raw.get("wall_time_s")), retries=_int(raw.get("retries")),
        pass_rate=_num(raw.get("pass_rate")), status=str(raw.get("status", "unknown")),
        agents_run=[str(a) for a in raw.get("agents_run") or []],
        agents_skipped=[str(a) for a in raw.get("agents_skipped") or []])


def _sum(values: list[float | int | None]) -> float | int | None:
    return None if not values or any(v is None for v in values) else sum(values)


def summarize(strategy: str, cells: list[Cell]) -> Summary:
    s = Summary(strategy=strategy, tasks=len(cells))
    s.calls, s.wall_s = _sum([c.calls for c in cells]), _sum([c.wall_s for c in cells])
    s.retries, s.cost = _sum([c.retries for c in cells]), _sum([c.cost for c in cells])
    rates = [c.pass_rate for c in cells if c.pass_rate is not None]
    s.pass_rate = sum(rates) / len(rates) if rates else None
    for c in cells:                     # never add measured to estimated: one bucket each
        bucket = s.tokens.setdefault(c.basis, {"in": 0, "out": 0, "tasks": 0, "unknown": 0})
        bucket["tasks"] += 1
        if c.tokens_in is None or c.tokens_out is None:
            bucket["unknown"] += 1
        bucket["in"] += c.tokens_in or 0
        bucket["out"] += c.tokens_out or 0
    return s


def list_files(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted((p.name for p in folder.glob("*.json") if FILE_RE.match(p.name)), reverse=True)


def load(folder: Path, selected: str | None = None) -> Comparison:
    files = list_files(folder)
    if selected is not None and selected not in files:
        return Comparison(files=files, selected=None, error="That results file does not exist.")
    name = selected or (files[0] if files else None)
    comp = Comparison(files=files, selected=name)
    if name is None:
        return comp
    try:
        data = json.loads((folder / name).read_text(encoding="utf-8"))
        raw_results = [r for r in data["results"] if isinstance(r, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        comp.error = f"Could not read {name}: expected a JSON object with a results list."
        return comp
    comp.meta = {k: data.get(k) for k in ("created_at", "provider", "preset") if data.get(k)}
    cells = [parse_cell(r) for r in raw_results]
    comp.cells = {(c.task, c.strategy): c for c in cells}
    comp.tasks = sorted({c.task for c in cells})
    strategies = [s for s in STRATEGIES if any(c.strategy == s for c in cells)]
    comp.summaries = [summarize(s, [c for c in cells if c.strategy == s]) for s in strategies]
    bases = {c.basis for c in cells}
    comp.mixed_bases = len(bases) > 1
    comp.comparable = len(strategies) > 1 and len(bases) == 1 and "unknown" not in bases
    if comp.comparable:
        totals = {s.strategy: sum(b["in"] + b["out"] for b in s.tokens.values())
                  for s in comp.summaries if not any(b["unknown"] for b in s.tokens.values())}
        if totals:
            lowest = min(totals.values())
            for s in comp.summaries:
                s.best = totals.get(s.strategy) == lowest
    return comp
