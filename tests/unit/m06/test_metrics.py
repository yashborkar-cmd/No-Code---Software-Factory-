"""T06-09: metrics pages with honest labels (AC-M06-07)."""

from __future__ import annotations

import re

from factory.schemas import Run, UsageRecord, utcnow
from factory.storage.repos import RunRepo, UsageRepo

ZERO_DOLLARS = re.compile(r"\$0(?:\.0+)?(?![\d.])")
RUN = "/runs/demo-run-1/metrics"


def section(html: str, id_: str) -> str:
    return html.split(f'id="{id_}"')[1].split("</section>")[0]


def test_ac_m06_07_estimated_tokens_and_unknown_cost_are_labelled(client):
    html = client.get(RUN).text
    assert "estimated" in html                         # LM-5's developer call
    assert "some calls have no configured price" in html
    cost_tile = re.search(r'Cost</div>\s*<div class="tile-value">([^<]*)<', html).group(1)
    assert cost_tile.strip() == "unknown"
    assert not ZERO_DOLLARS.search(html)


def test_per_ticket_rows_label_each_source(client):
    table = section(client.get(RUN).text, "per-ticket")
    row5 = re.search(r"<tr><td><a href=\"/tickets/LM-5\">.*?</tr>", table, re.S).group(0)
    assert "estimated" in row5 and "unknown" in row5          # estimated tokens, unknown cost
    row2 = re.search(r"<tr><td><a href=\"/tickets/LM-2\">.*?</tr>", table, re.S).group(0)
    assert "provider" in row2 and "$0.0089" in row2
    row1 = re.search(r"<tr><td><a href=\"/tickets/LM-1\">.*?</tr>", table, re.S).group(0)
    assert row1.count("unknown") >= 2                         # tokens and cost unknown


def test_per_agent_table_and_tiles(client):
    html = client.get(RUN).text
    agents = section(html, "per-agent")
    for name in ("classifier", "analyst", "architect", "developer", "qa"):
        assert f"<td>{name}</td>" in agents
    assert "LLM calls" in html and "9" in html
    assert "1 hit / 8 miss" in html                           # the seeded cache hit
    assert "Retries" in html and "Average latency" in html and "Run duration" in html
    assert "Agents run" in html and "Test pass rate" in html and "n/a" in html


def test_fully_priced_run_shows_real_money_and_provider_badge(client, conn):
    RunRepo(conn).create(Run(id="r2", project_id="demo-leave", epic_key="LM-1",
                             strategy="parallel", preset="lean", status="done", stop_reason=None,
                             started_at=utcnow(), finished_at=utcnow()))
    for i, (tin, tout, cost) in enumerate([(100, 50, 0.001), (200, 80, 0.002)]):
        UsageRepo(conn).record(UsageRecord(
            id=f"u{i}", run_id="r2", ticket_key="LM-4", agent="developer", model="m", attempt=1 + i,
            input_tokens=tin, output_tokens=tout, token_source="provider", cost_usd=cost,
            cost_source="configured_price", latency_ms=1000, cache_hit=False, status="ok",
            error_type=None, created_at=utcnow()))
    html = client.get("/runs/r2/metrics").text
    assert "$0.0030" in html and "300" in html and "130" in html
    assert "incomplete" not in html and "estimated" not in html
    assert "configured price" in html
    assert re.search(r"Retries</div>\s*<div class=\"tile-value\">1<", html)


def test_run_without_calls_says_n_a_not_zero_cost(client, conn):
    RunRepo(conn).create(Run(id="r3", project_id="demo-leave", epic_key="LM-1",
                             strategy="parallel", preset="lean", status="queued",
                             stop_reason=None, started_at=utcnow(), finished_at=None))
    html = client.get("/runs/r3/metrics").text
    assert re.search(r"Cost</div>\s*<div class=\"tile-value\">n/a<", html)
    assert not ZERO_DOLLARS.search(html)


def test_overall_metrics_lists_runs(client):
    html = client.get("/metrics").text
    assert "Metrics, all runs" in html and "/runs/demo-run-1/metrics" in html
    assert not ZERO_DOLLARS.search(html)


def test_unknown_run_404(client):
    assert client.get("/runs/nope/metrics").status_code == 404
