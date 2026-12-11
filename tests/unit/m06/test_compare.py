"""T06-14: strategy comparison page (AC-M06-08)."""

from __future__ import annotations

import json
import re

import pytest

ZERO_DOLLARS = re.compile(r"\$0(?:\.0+)?(?![\d.])")


def result(task, strategy, calls, tin, tout, basis="measured", cost=None, wall=30.0, rate=1.0):
    r = {"task": task, "strategy": strategy, "calls": calls, "retries": 0, "wall_time_s": wall,
         "pass_rate": rate, "status": "done", "agents_run": ["developer"],
         "agents_skipped": ["architect"]}
    r[basis] = {"tokens_in": tin, "tokens_out": tout}
    if basis == "measured":
        r["measured"]["cost_usd"] = cost
    return r


def write(env, name, results, **meta):
    folder = env["data"] / "benchmarks"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps({"created_at": "2026-12-12T10:00:00Z",
                                           "provider": "mock", "preset": "balanced", **meta,
                                           "results": results}), encoding="utf-8")


@pytest.fixture
def sample(seeded):
    rows = []
    for strategy, factor in (("sequential", 3), ("adaptive", 2), ("parallel", 1)):
        for task in ("bug-fix", "feature"):
            rows.append(result(task, strategy, 10 * factor, 1000 * factor, 500 * factor,
                               cost=0.01 * factor if task == "bug-fix" else None,
                               wall=60 / factor))
    write(seeded, "20261212T100000.json", rows)
    return seeded


def test_flag_off_hides_the_page_and_the_nav_link(client):
    assert client.get("/compare").status_code == 404
    assert "/compare" not in client.get("/").text


def test_nav_link_when_flag_on(make, sample):
    assert 'href="/compare"' in make(strategy_comparison=True).get("/").text


def test_ac_m06_08_renders_three_strategies_side_by_side(make, sample):
    html = make(strategy_comparison=True).get("/compare").text
    summary = html.split('id="summary"')[1].split("</section>")[0]
    for strategy in ("Sequential", "Adaptive", "Parallel"):
        assert strategy in summary
    assert 'data-strategy="parallel" class="best"' in summary
    assert summary.count("lowest tokens") == 1
    tasks = html.split('id="tasks"')[1]
    assert "bug-fix" in tasks and "feature" in tasks and "skipped architect" in tasks
    assert "All token figures here are on the same basis" in html


def test_missing_cost_is_unknown_never_zero(make, sample):
    html = make(strategy_comparison=True).get("/compare").text
    assert "unknown" in html.split('id="summary"')[1]            # the feature task has no price
    assert not ZERO_DOLLARS.search(html)


def test_ac_m06_08_refuses_to_mix_estimated_with_measured(make, seeded):
    rows = [result("t1", "sequential", 10, 1000, 500),
            result("t1", "adaptive", 8, 900, 400),
            result("t1", "parallel", 6, 700, 300, basis="estimated"),
            result("t2", "parallel", 5, 100, 100)]                 # parallel: measured + estimated
    write(seeded, "20261212T110000.json", rows)
    html = make(strategy_comparison=True).get("/compare").text
    assert 'id="mixed-note"' in html and "Not comparable" in html
    assert "lowest tokens" not in html                            # nothing is ranked
    summary = html.split('id="summary"')[1].split("</section>")[0]
    parallel = re.search(r'<tr data-strategy="parallel".*?</tr>', summary, re.S).group(0)
    assert "1,000" in parallel and "200" in parallel              # 700+300 estimated, 100+100 measured
    assert "1,200" not in parallel                                # never added together
    assert parallel.count("badge-amber") >= 1 and parallel.count("badge-green") >= 1


def test_unknown_tokens_are_not_ranked_or_added(make, seeded):
    rows = [result("t", "sequential", 10, 1000, 500),
            {"task": "t", "strategy": "parallel", "calls": 4, "status": "done"}]
    write(seeded, "20261212T120000.json", rows)
    html = make(strategy_comparison=True).get("/compare").text
    assert "Not comparable" in html and "lowest tokens" not in html
    parallel = re.search(r'<tr data-strategy="parallel".*?</tr>', html, re.S).group(0)
    assert "unknown" in parallel


def test_flat_result_fields_are_understood(make, seeded):
    rows = [{"task": "t", "strategy": s, "calls": 3, "tokens_in": 10, "tokens_out": 5,
             "tokens_source": "estimated", "cost_usd": 0.5, "wall_time_s": 1, "pass_rate": 0.5,
             "status": "done"} for s in ("sequential", "parallel")]
    write(seeded, "flat.json", rows)
    html = make(strategy_comparison=True).get("/compare").text
    assert "estimated" in html and "$0.5" not in html            # an estimate never gets a price


def test_no_file_and_bad_file(make, seeded):
    client = make(strategy_comparison=True)
    assert "No benchmark results yet" in client.get("/compare").text
    folder = seeded["data"] / "benchmarks"
    folder.mkdir(parents=True)
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    assert "Could not read broken.json" in client.get("/compare").text


def test_file_selection_is_confined_to_the_folder(make, sample):
    client = make(strategy_comparison=True)
    assert client.get("/compare?file=20261212T100000.json").status_code == 200
    assert client.get("/compare?file=../factory.db").status_code == 404
    assert client.get("/compare?file=nope.json").status_code == 404
