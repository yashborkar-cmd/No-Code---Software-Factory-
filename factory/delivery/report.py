"""Render the delivery report (`report.md` and `report.html`) from `ReportData`.

Both outputs come from one prepared view, so they always say the same thing. Costs and token
counts are labelled with their source; an unknown cost is "unknown", never 0.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader

from factory.core.redaction import redact
from factory.delivery.data import ReportData

TEMPLATES = Path(__file__).parent / "templates"
SUMMARY_END = "## Assumptions"


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), keep_trailing_newline=True,
                      autoescape=lambda name: ".html." in (name or ""), trim_blocks=True,
                      lstrip_blocks=True)
    env.filters["cell"] = lambda v: str(v).replace("|", "\\|").replace("\n", " ").strip()
    return env


def _percent(rate: float | None) -> str:
    return "no criteria" if rate is None else f"{rate:.0%}"


def _tokens(value: int | None) -> str:
    return "unknown" if value is None else f"{value:,}"


def _seconds(value: float | None) -> str:
    if value is None:
        return "unknown"
    minutes, seconds = divmod(round(value), 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


def _clean(text: str, location: str = "report") -> str:
    """Free text from the user or an agent, with any secret masked."""
    return redact(text, location).text


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{kind}: {n}" for kind, n in sorted(counts.items())) or "none"


def _view(data: ReportData) -> dict[str, Any]:
    m = data.metrics
    if m.cost_usd is None:
        cost = "unknown (no price configured for the calls made)" if m.calls else "unknown"
    else:
        cost = f"${m.cost_usd:.4f} (configured price)"
    sources = ", ".join(m.token_sources) or "unknown"
    return {
        "d": data,
        "request": _clean(data.request),
        "labels": ", ".join(data.labels) or "none",
        "pass_rate": _percent(data.pass_rate),
        "preview_expires": (data.preview_expires.strftime("%Y-%m-%d %H:%M UTC")
                            if data.preview_expires else None),
        "assumptions": [_clean(a) for a in data.assumptions],
        "parked": [(p.id, _clean(p.title), _clean(p.reason)) for p in data.parked],
        "metrics": {
            "calls": m.calls, "cache_hits": m.cache_hits, "errors": m.errors,
            "tokens": f"{_tokens(m.input_tokens)} in, {_tokens(m.output_tokens)} out "
                      f"(source: {sources})",
            "cost": cost, "time": _seconds(m.seconds), "retries": m.retries,
            "run": ", ".join(m.agents_run) or "none",
            "skipped": ", ".join(m.agents_skipped) or "none",
        },
        "request_masked": _counts(data.sensitive.request_counts),
        "repo_masked": _counts(data.sensitive.repository_counts),
        "isolation_warning": data.isolation == "subprocess",
    }


def render_report(data: ReportData) -> tuple[str, str]:
    """(markdown, html) of the same report."""
    env, view = _env(), _view(data)
    return (env.get_template("report.md.j2").render(**view),
            env.get_template("report.html.j2").render(**view))


def summary_markdown(markdown: str) -> str:
    """The summary and criteria table: the head of the report, for a pull request body."""
    head, _, _ = markdown.partition(f"\n{SUMMARY_END}")
    return head.rstrip() + "\n"


__all__ = ["render_report", "summary_markdown"]
