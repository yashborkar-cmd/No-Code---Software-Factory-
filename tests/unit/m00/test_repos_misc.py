"""T00-18 / AC-M00-10: alert, usage, cache, delivery repositories; unknown cost stays None."""

from datetime import timedelta

import pytest

from factory.core.errors import ContractError
from factory.core.interfaces import PreviewHandle
from factory.schemas import Alert, Delivery, LLMResponse, Run, UsageRecord, utcnow
from factory.storage.repos.alerts import AlertRepo
from factory.storage.repos.cache import CacheRepo
from factory.storage.repos.deliveries import DeliveryRepo, PreviewRepo
from factory.storage.repos.runs import RunRepo
from factory.storage.repos.tickets import TicketRepo
from factory.storage.repos.usage import UsageRepo


@pytest.fixture
def run(tmp_db, project):
    return RunRepo(tmp_db).create(Run(id="r1", project_id="p1", epic_key="LM-1",
                                      strategy="adaptive", preset="balanced", status="running",
                                      stop_reason=None, started_at=utcnow(), finished_at=None))


def usage(i: int, cost: float | None, tokens: int | None = 10, cache_hit: bool = False,
          run_id: str | None = "r1") -> UsageRecord:
    return UsageRecord(id=f"u{i}", run_id=run_id, ticket_key="LM-2", agent="developer",
                       model="m", attempt=1, input_tokens=tokens, output_tokens=tokens,
                       token_source="provider" if tokens is not None else "unknown",
                       cost_usd=cost,
                       cost_source="configured_price" if cost is not None else "unknown",
                       latency_ms=100, cache_hit=cache_hit, status="ok", error_type=None,
                       created_at=utcnow() + timedelta(seconds=i))


def alert(alert_id: str, minutes: int) -> Alert:
    return Alert(id=alert_id, run_id="r1", ticket_key=None, kind="low_pass_rate", severity="P1",
                 question="Pass rate is 70%. Deliver?", evidence="7/10 criteria",
                 options=["deliver_needs_review", "retry"], default_option="deliver_needs_review",
                 deadline=utcnow() + timedelta(minutes=minutes), status="open", answer=None)


def test_ac_m00_10_unknown_cost_is_none(tmp_db, run) -> None:
    repo = UsageRepo(tmp_db)
    repo.record(usage(1, None, tokens=None))
    stored = repo.for_run("r1")[0]
    assert stored.cost_usd is None
    assert stored.input_tokens is None and stored.output_tokens is None
    raw = tmp_db.execute("SELECT cost_usd, input_tokens FROM usage_records").fetchone()
    assert raw["cost_usd"] is None and raw["input_tokens"] is None
    totals = UsageRepo.totals(repo.for_run("r1"))
    assert totals["cost_usd"] is None
    assert totals["input_tokens"] is None
    assert totals["unknown_cost_calls"] == 1


def test_ac_m00_10_mixed_costs_total_is_none(tmp_db, run) -> None:
    repo = UsageRepo(tmp_db)
    repo.record(usage(1, 0.25))
    repo.record(usage(2, None))
    assert UsageRepo.totals(repo.for_run("r1"))["cost_usd"] is None
    assert UsageRepo.totals(repo.for_run("r1")[:1])["cost_usd"] == 0.25


def test_ac_m00_10_zero_cost_stays_zero(tmp_db, run) -> None:
    repo = UsageRepo(tmp_db)
    repo.record(usage(1, 0.0))
    assert repo.for_run("r1")[0].cost_usd == 0.0
    assert UsageRepo.totals(repo.for_run("r1"))["cost_usd"] == 0.0


def test_ac_m00_10_ticket_and_delivery_none(tmp_db, run, make_ticket) -> None:
    tickets = TicketRepo(tmp_db)
    ticket = make_ticket(tickets, cost_usd=None)
    assert tickets.get(ticket.key).cost_usd is None
    tickets.update(ticket.key, cost_usd=0.5)
    tickets.update(ticket.key, cost_usd=None)
    assert tickets.get(ticket.key).cost_usd is None
    deliveries = DeliveryRepo(tmp_db)
    deliveries.save(Delivery(run_id="r1", preview_url=None, zip_path=None,
                             report_path="report.md", pass_rate=None, labels=[], branch=None,
                             pr_url=None))
    assert deliveries.get("r1").pass_rate is None


def test_usage_totals_and_queries(tmp_db, run) -> None:
    repo = UsageRepo(tmp_db)
    repo.record(usage(1, 0.1))
    repo.record(usage(2, 0.2))
    repo.record(usage(3, None, tokens=0, cache_hit=True))
    repo.record(usage(4, 0.3, run_id=None))
    totals = UsageRepo.totals(repo.for_run("r1"))
    assert totals["calls"] == 3 and totals["cache_hits"] == 1
    assert totals["input_tokens"] == 20
    assert totals["cost_usd"] == pytest.approx(0.3)
    assert len(repo.for_ticket("LM-2")) == 4
    assert UsageRepo.totals([])["cost_usd"] is None


def test_alerts(tmp_db, run) -> None:
    repo = AlertRepo(tmp_db)
    late = repo.create(alert("a1", minutes=-1))
    repo.create(alert("a2", minutes=30))
    assert [a.id for a in repo.list_open("r1")] == ["a1", "a2"]
    assert [a.id for a in repo.due()] == ["a1"]
    defaulted = repo.default("a1")
    assert (defaulted.status, defaulted.answer) == ("defaulted", late.default_option)
    with pytest.raises(ContractError):
        repo.answer("a2", "something else")
    answered = repo.answer("a2", "retry")
    assert (answered.status, answered.answer) == ("answered", "retry")
    with pytest.raises(ContractError):
        repo.answer("a2", "retry")
    assert repo.list_open() == []
    assert repo.get("a1") == defaulted


def test_cache(tmp_db) -> None:
    repo = CacheRepo(tmp_db)
    response = LLMResponse(content="ok", input_tokens=3, output_tokens=1, total_tokens=4,
                           token_source="provider", model="m", latency_ms=10,
                           finish_reason="stop", provider_meta={})
    assert repo.get("k") is None
    repo.put("k", response)
    assert repo.get("k") == response
    assert repo.get("k") == response
    assert repo.hits("k") == 2
    assert repo.clear() == 1


def test_delivery_upsert(tmp_db, run) -> None:
    repo = DeliveryRepo(tmp_db)
    first = Delivery(run_id="r1", preview_url=None, zip_path="d.zip", report_path="r.md",
                     pass_rate=0.7, labels=["needs_review"], branch=None, pr_url=None)
    repo.save(first)
    repo.save(first.model_copy(update={"pass_rate": 0.9, "labels": []}))
    stored = repo.get("r1")
    assert (stored.pass_rate, stored.labels) == (0.9, [])
    assert repo.get("r2") is None


def test_previews(tmp_db) -> None:
    repo = PreviewRepo(tmp_db)
    old = repo.add(PreviewHandle(id="pv1", url="http://127.0.0.1:1", container_id=None,
                                 expires_at=utcnow() - timedelta(minutes=1)), "r1")
    repo.add(PreviewHandle(id="pv2", url="http://127.0.0.1:2", container_id="c2",
                           expires_at=utcnow() + timedelta(minutes=30)), None)
    assert [p.id for p in repo.running()] == ["pv1", "pv2"]
    assert repo.expired() == [old]
    repo.stop("pv1")
    assert [p.id for p in repo.running()] == ["pv2"]
