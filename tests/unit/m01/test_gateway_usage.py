"""T01-15: a usage row per attempt and a usage event on the ticket (AC-M01-07, AC-M01-03)."""

import pytest

from factory.core.errors import ProviderFatal
from factory.llm.cache import ResponseCache
from factory.llm.gateway import Gateway
from factory.llm.models import ModelsConfig
from factory.schemas import Project, ProjectSource, Run, Ticket, utcnow
from factory.schemas.common import CostSource, TokenSource
from factory.storage.repos import CacheRepo, EventLog, ProjectRepo, RunRepo, TicketRepo, UsageRepo
from tests.unit.m01.conftest import make_policy, make_request

PRICED = ModelsConfig.model_validate({
    "tiers": {"cheap": "mock-cheap", "strong": "mock-strong"},
    "models": {"mock-cheap": {"provider": "mock", "price_in_per_mtok": 1.0,
                              "price_out_per_mtok": 2.0}}})


@pytest.fixture
def board(db):
    now = utcnow()
    ProjectRepo(db).create(Project(id="p1", key="LM", name="Leave", created_at=now,
                                   source=ProjectSource(kind="new")))
    RunRepo(db).create(Run(id="run-1", project_id="p1", epic_key="LM-1", strategy="adaptive",
                           preset="balanced", status="running", stop_reason=None,
                           started_at=now, finished_at=None))
    tickets = TicketRepo(db)
    tickets.create(Ticket(key=tickets.next_key("p1"), project_id="p1", epic_key=None,
                          type="task", title="T", description="", status="in_progress",
                          ledger_state=None, priority=1, assignee="developer", criteria_ids=[],
                          attempts=0, tokens_in=0, tokens_out=0, cost_usd=None, markers=[],
                          created_at=now, updated_at=now))
    return db


def gateway(provider, models, fake_time, db):
    return Gateway(provider, policy=make_policy(), models=models,
                   cache=ResponseCache(CacheRepo(db)), usage=UsageRepo(db), events=EventLog(db),
                   tickets=TicketRepo(db), runs=RunRepo(db),
                   sleep=fake_time.sleep, clock=fake_time.clock)


async def test_ac_m01_03_each_attempt_is_a_usage_row(make_mock, models, fake_time, board):
    gw = gateway(make_mock(script=["rate_limit", "timeout", "ok"]), models, fake_time, board)
    await gw.call(make_request())
    rows = UsageRepo(board).for_run("run-1")
    assert [(r.attempt, r.status, r.error_type) for r in rows] == [
        (1, "error", "RateLimited"), (2, "error", "ProviderTimeout"), (3, "ok", None)]
    assert rows[0].input_tokens is None and rows[0].cost_usd is None
    assert rows[0].token_source == TokenSource.unknown
    assert rows[2].token_source == TokenSource.provider and rows[2].input_tokens > 0


async def test_fatal_attempt_is_recorded(make_mock, models, fake_time, board):
    with pytest.raises(ProviderFatal):
        await gateway(make_mock(script=["fatal"]), models, fake_time, board).call(make_request())
    [row] = UsageRepo(board).for_run("run-1")
    assert (row.status, row.error_type) == ("error", "ProviderFatal")


async def test_ac_m01_07_missing_counts_are_estimated_and_cost_unknown(make_mock, models,
                                                                       fake_time, board):
    await gateway(make_mock(report_usage=False), models, fake_time, board).call(
        make_request("abcdefgh"))
    [row] = UsageRepo(board).for_run("run-1")
    assert row.token_source == TokenSource.estimated and row.input_tokens == 2
    assert row.cost_usd is None and row.cost_source == CostSource.unknown


async def test_ac_m01_07_known_price_and_provider_counts_give_cost(make_mock, fake_time, board):
    out = await gateway(make_mock(), PRICED, fake_time, board).call(make_request("abcdefgh"))
    [row] = UsageRepo(board).for_run("run-1")
    expected = (row.input_tokens * 1.0 + row.output_tokens * 2.0) / 1_000_000
    assert row.cost_usd == pytest.approx(expected)
    assert row.cost_source == CostSource.configured_price
    assert "estimated_cost_usd" not in out.provider_meta


async def test_ac_m01_07_estimated_cost_kept_apart(make_mock, fake_time, board):
    out = await gateway(make_mock(report_usage=False), PRICED, fake_time, board).call(
        make_request("abcdefgh"))
    [row] = UsageRepo(board).for_run("run-1")
    assert row.cost_usd is None
    assert out.provider_meta["estimated_cost_usd"] > 0


async def test_cache_hit_row_has_zero_new_tokens(make_mock, models, fake_time, board):
    gw = gateway(make_mock(), models, fake_time, board)
    await gw.call(make_request("same"))
    await gw.call(make_request("same"))
    rows = UsageRepo(board).for_run("run-1")
    assert [r.cache_hit for r in rows] == [False, True]
    assert (rows[1].input_tokens, rows[1].output_tokens) == (0, 0)
    totals = UsageRepo.totals(rows)
    assert totals["cache_hits"] == 1 and totals["input_tokens"] == rows[0].input_tokens


async def test_usage_event_on_the_ticket(make_mock, models, fake_time, board):
    gw = gateway(make_mock(script=["timeout", "ok"]), models, fake_time, board)
    await gw.call(make_request(ticket_key="LM-1"))
    events = [e for e in EventLog(board).for_ticket("LM-1") if e.kind == "usage"]
    assert [e.data["status"] for e in events] == ["error", "ok"]
    assert events[1].data["token_source"] == "provider" and events[1].actor == "developer"
    assert events[1].data["input_tokens"] > 0


async def test_no_ticket_means_no_event(make_mock, models, fake_time, board):
    await gateway(make_mock(), models, fake_time, board).call(make_request())
    assert all(e.kind != "usage" for e in EventLog(board).since("p1"))


async def test_run_preset_sets_the_budget(make_mock, models, fake_time, board):
    from factory.core.errors import BudgetExceeded

    RunRepo(board).create(Run(id="run-lean", project_id="p1", epic_key="LM-1",
                              strategy="adaptive", preset="lean", status="running",
                              stop_reason=None, started_at=utcnow(), finished_at=None))
    gw = gateway(make_mock(), models, fake_time, board)
    lean = make_policy().budgets.lean.max_tokens
    with pytest.raises(BudgetExceeded):
        await gw.call(make_request(run_id="run-lean", max_tokens=lean))
    await gw.call(make_request(run_id="run-1", max_tokens=lean))
