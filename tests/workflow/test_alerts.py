"""T05-15: the alert service: dedupe, deadlines, defaults, answers, notifications."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from factory.orchestration.alerts import AlertService, affected_stories, tickets_of
from factory.orchestration.fakes import mock_deps
from factory.orchestration.runner import create_run
from factory.schemas.alerts import AlertKind
from factory.schemas.runs import JobKind
from factory.schemas.specs import ClarifyingQuestion
from factory.schemas.tickets import TicketMarker
from factory.storage.repos import EventLog
from tests.unit.m04.samples import todo_requirements
from tests.workflow.conftest import make_policy, new_project

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
A7 = AlertKind.high_impact_ambiguity


@pytest.fixture
def setup(tmp_path):
    sent = []
    deps = mock_deps(tmp_path, policy=make_policy(features={"notifications": True}),
                     notifier=sent.append, clock=lambda: NOW)
    project = new_project(deps)
    epic = deps.tickets.create_epic(project.id, "E", "r")
    req = todo_requirements()
    stories = [deps.tickets.create_story(project.id, epic.key, s, req.criteria)
               for s in req.stories]
    run = create_run(deps, project.id, epic.key)
    yield deps, run, [s.key for s in stories], sent
    deps.conn.close()


def _raise(svc, run, keys, question="Store personal data?", kind=A7):
    return svc.raise_alert(run.id, kind, question=question, evidence="analyst question",
                           default_option="no", options=["yes", "no"], ticket_keys=keys)


def test_raise_sets_deadline_escalates_emits_and_notifies(setup):
    deps, run, keys, sent = setup
    alert = _raise(AlertService(deps), run, keys[:1])
    assert alert.deadline == NOW + timedelta(seconds=900)            # policy deadline_s
    assert alert.status == "open" and alert.ticket_key == keys[0]
    assert tickets_of(alert) == keys[:1]
    assert TicketMarker.escalated in deps.tickets.get(keys[0]).markers
    assert TicketMarker.escalated not in deps.tickets.get(keys[1]).markers
    events = [e for e in EventLog(deps.conn).since(run.project_id) if e.kind == "alert"]
    assert len(events) == 1 and events[0].data["alert_id"] == alert.id
    assert sent == [alert]


def test_one_alert_per_root_cause(setup):
    deps, run, keys, sent = setup
    svc = AlertService(deps)
    first = _raise(svc, run, keys)
    assert _raise(svc, run, keys, question="  store PERSONAL data? ").id == first.id
    assert _raise(svc, run, keys, question="Take payments?").id != first.id
    svc.answer(first.id, "yes")
    assert _raise(svc, run, keys).id == first.id              # 7: never asked twice
    four = _raise(svc, run, keys, question="Provider down", kind=AlertKind.provider_failure)
    svc.answer(four.id, "yes")
    again = _raise(svc, run, keys, question="Provider down", kind=AlertKind.provider_failure)
    assert again.id != four.id                                # 4 may recur after a retry
    assert len(sent) == 4


def test_answer_closes_unescalates_and_enqueues_a_resume(setup):
    deps, run, keys, _ = setup
    svc = AlertService(deps)
    a, b = _raise(svc, run, keys[:1]), _raise(svc, run, keys, question="Take payments?")
    svc.answer(a.id, "yes")
    assert deps.alerts.get(a.id).status == "answered"
    assert TicketMarker.escalated in deps.tickets.get(keys[0]).markers   # b still open
    svc.answer(b.id, "no")
    assert TicketMarker.escalated not in deps.tickets.get(keys[0]).markers
    jobs = deps.jobs.list("queued")
    assert [(j.kind, j.payload["answer"]) for j in jobs] == [(JobKind.resume, "yes"),
                                                              (JobKind.resume, "no")]
    assert jobs[0].payload == {"run_id": run.id, "alert_id": a.id, "answer": "yes"}


def test_sweep_applies_defaults_after_the_deadline(setup):
    deps, run, keys, _ = setup
    svc = AlertService(deps)
    seven = _raise(svc, run, keys[:1])
    ten = svc.raise_alert(run.id, AlertKind.low_pass_rate, question="Low pass rate",
                          evidence="e", default_option="needs_review", ticket_keys=[])
    assert svc.sweep(NOW + timedelta(seconds=60)) == []
    done = svc.sweep(NOW + timedelta(seconds=901))
    assert {a.id for a in done} == {seven.id, ten.id}
    assert deps.alerts.get(seven.id).status == "defaulted"
    assert deps.alerts.get(seven.id).answer == "no"
    assert TicketMarker.escalated not in deps.tickets.get(keys[0]).markers
    jobs = deps.jobs.list("queued")                        # alert 10: nothing waits
    assert [j.payload["alert_id"] for j in jobs] == [seven.id]


def test_notifier_failure_never_breaks_the_run(setup):
    deps, run, keys, _ = setup

    def broken(alert):
        raise ConnectionError("smtp down")

    deps.notifier = broken
    assert _raise(AlertService(deps), run, keys).status == "open"


def test_no_notification_with_the_flag_off(setup):
    deps, run, keys, sent = setup
    deps.policy_source = make_policy()
    _raise(AlertService(deps), run, keys)
    assert sent == []


def test_affected_stories():
    req = todo_requirements()
    q = ClarifyingQuestion(text="Should deleting a to-do also erase its owner's personal "
                                "data?", blocking=True, impact="high",
                           default_answer="Yes, erase it")
    assert affected_stories(q, req) == ["US-2"]
    vague = q.model_copy(update={"text": "Is this GDPR compliant?"})
    assert affected_stories(vague, req) == ["US-1", "US-2"]          # conservative
