"""Delivery hand-off. The `deliver` node calls M07's `build_delivery(run_id, state, deps)`
when `factory.delivery` exists; until then `fallback_delivery` writes a short report and
a zip of the final workspace (no preview, no outward action).
"""

from __future__ import annotations

import importlib.util
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from factory.core.paths import check_id
from factory.onboarding.files import HEAVY_DIRS, walk
from factory.orchestration.deps import Deps
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.runs import Delivery, DeliveryLabel


def criteria_pass_rate(coverage: dict[str, str] | None) -> float | None:
    """Passed criteria / all criteria; None when there are none."""
    if not coverage:
        return None
    return sum(1 for v in coverage.values() if v == "pass") / len(coverage)


def builder(deps: Deps) -> Callable[[str, dict[str, Any], Deps], Delivery]:
    if deps.build_delivery is not None:
        return deps.build_delivery
    if importlib.util.find_spec("factory.delivery") is not None:
        module = importlib.import_module("factory.delivery")
        if hasattr(module, "build_delivery"):
            return module.build_delivery
    return fallback_delivery


def _report(run_id: str, state: dict[str, Any], deps: Deps) -> str:
    profile = state.get("task_profile")
    report = state.get("test_report")
    lines = [f"# Delivery {run_id}", "", f"Request: {state.get('request', '')}",
             f"Route: {profile.route.value if profile else 'unknown'}",
             f"Status: {state.get('run_status', 'unknown')}",
             f"Labels: {', '.join(state.get('labels') or []) or 'none'}",
             "Pass rate: " + (f"{state['pass_rate']:.0%}" if state.get("pass_rate") is not None
                              else "no criteria")]
    if state.get("stop_reason"):
        lines.append(f"Stopped: {state['stop_reason']}")
    if report is not None and report.criteria_coverage:
        lines += ["", "| Criterion | Result |", "|---|---|"]
        lines += [f"| {c} | {r} |" for c, r in sorted(report.criteria_coverage.items())]
    requirements = state.get("requirements")
    if requirements is not None and requirements.assumptions:
        lines += ["", "Assumptions:", *(f"- {a}" for a in requirements.assumptions)]
    parked = [tid for tid, r in (state.get("task_results") or {}).items()
              if r.get("status") == "parked"]
    if parked:
        lines += ["", "Parked tasks: " + ", ".join(parked)]
    records = deps.usage.for_run(run_id)
    totals = deps.usage.totals(records) if records else {}
    if totals:
        lines += ["", "Metrics: " + ", ".join(f"{k}={v}" for k, v in sorted(totals.items()))]
    skipped = state.get("skipped_agents") or []
    lines += [f"Agents skipped: {', '.join(str(a) for a in skipped) or 'none'}"]
    return "\n".join(lines) + "\n"


def fallback_delivery(run_id: str, state: dict[str, Any], deps: Deps) -> Delivery:
    folder = deps.data_dir / "deliveries" / check_id(run_id, "run id")
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder / "report.md"
    report_path.write_bytes(_report(run_id, state, deps).encode("utf-8"))
    ws = RunWorkspace(deps.workspaces_root, state["project_id"], run_id)
    zip_path: Path | None = None
    if ws.main.is_dir() and (state.get("plan") is not None and state["plan"].tasks):
        zip_path = folder / "project.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry in walk(ws.main, skip_dirs=HEAVY_DIRS, skip_env=True):
                archive.write(ws.main / entry.relative, entry.relative)
            archive.write(report_path, "FACTORY_REPORT.md")
    labels = [DeliveryLabel(lb) for lb in state.get("labels") or []
              if lb in DeliveryLabel.__members__]
    return Delivery(run_id=run_id, preview_url=None,
                    zip_path=str(zip_path) if zip_path else None,
                    report_path=str(report_path), pass_rate=state.get("pass_rate"),
                    labels=labels, branch=None, pr_url=None)


__all__ = ["builder", "criteria_pass_rate", "fallback_delivery"]
