"""Human alerts 4, 7 and 10: raise (one per root cause), deadlines, safe defaults, answers.

- 4 provider failure: the whole run pauses at its checkpoint (LangGraph `interrupt`);
  `retry` resumes it, the default after the deadline delivers a partial result.
- 7 high-impact ambiguity: only the stories touching the question wait; the default
  answer (most restrictive) is applied after the deadline and recorded as an assumption.
- 10 low pass rate: notification only; the delivery is labelled `needs_review`.

Creating an alert writes the `Alert`, marks the affected tickets `escalated`, appends an
`alert` event and calls the notifier when `features.notifications` is on. Answers come
from the web app (`answer`) or the deadline sweeper (`sweep`); both enqueue a `resume`
job that the worker turns into `Command(resume=answer)`.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from factory.core.ids import new_id
from factory.orchestration.deps import Deps
from factory.schemas.alerts import Alert, AlertKind
from factory.schemas.common import Severity
from factory.schemas.runs import JobKind, RunStatus
from factory.schemas.specs import ClarifyingQuestion, RequirementsSpec
from factory.schemas.tickets import TicketMarker

if TYPE_CHECKING:
    from factory.orchestration.runtime import RunContext

log = logging.getLogger(__name__)
ACTOR = "orchestrator"
TICKETS_LINE = "Affected tickets: "
RETRY, DELIVER_PARTIAL = "retry", "deliver_partial"
ACCEPT, NEEDS_REVIEW = "accept", "needs_review"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"should", "would", "could", "which", "their", "there", "about", "after", "before",
         "when", "what", "with", "from", "that", "this", "have", "will", "into", "only",
         "also", "does", "they", "them", "other", "every", "each", "some", "user", "users"}


def fingerprint(kind: AlertKind | str, root_cause: str) -> str:
    text = f"{AlertKind(kind).value}|{' '.join(root_cause.lower().split())}"
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def _stems(text: str) -> set[str]:
    return {w[:5] for w in _WORD.findall(text.lower()) if len(w) >= 4 and w not in _STOP}


def affected_stories(question: ClarifyingQuestion, spec: RequirementsSpec) -> list[str]:
    """Story ids whose text or criteria share words with the question; every story when
    none does (the conservative choice)."""
    words = _stems(question.text)
    criteria = {c.id: f"{c.given} {c.when} {c.then}" for c in spec.criteria}
    hits = []
    for story in spec.stories:
        text = " ".join([story.as_a, story.i_want, story.so_that,
                         *(criteria.get(c, "") for c in story.criteria_ids)])
        if words & _stems(text):
            hits.append(story.id)
    return hits or [s.id for s in spec.stories]


def tickets_of(alert: Alert) -> list[str]:
    for line in alert.evidence.splitlines():
        if line.startswith(TICKETS_LINE):
            return [k.strip() for k in line[len(TICKETS_LINE):].split(",") if k.strip()]
    return [alert.ticket_key] if alert.ticket_key else []


class AlertService:
    def __init__(self, deps: Deps) -> None:
        self.deps = deps

    def _deadline(self, kind: AlertKind) -> datetime:
        seconds = getattr(self.deps.policy.alerts.deadline_s, AlertKind(kind).value)
        return self.deps.clock() + timedelta(seconds=seconds)

    def _project_of(self, run_id: str) -> tuple[str, str]:
        run = self.deps.runs.get(run_id)
        if run is None:
            raise ValueError(f"unknown run {run_id}")
        return run.project_id, run.epic_key

    # ---- raise ---------------------------------------------------------------------
    def raise_alert(self, run_id: str, kind: AlertKind, *, question: str, evidence: str,
                    default_option: str, options: list[str] | None = None,
                    ticket_keys: list[str] | None = None,
                    severity: Severity = Severity.P1) -> Alert:
        """Create an alert, or return the existing one for the same root cause (an open
        one for alert 4, which may recur after a retry; any one for 7 and 10)."""
        kind = AlertKind(kind)
        fp = fingerprint(kind, question)
        for existing in self.deps.alerts.list(run_id):
            if existing.kind != kind or fingerprint(kind, existing.question) != fp:
                continue
            if kind != AlertKind.provider_failure or existing.status == "open":
                return existing
        keys = list(dict.fromkeys(ticket_keys or []))
        body = evidence + (f"\n{TICKETS_LINE}{', '.join(keys)}" if keys else "")
        alert = self.deps.alerts.create(Alert(
            id=new_id(), run_id=run_id, ticket_key=keys[0] if keys else None, kind=kind,
            severity=severity, question=question, evidence=body, options=options or [],
            default_option=default_option, deadline=self._deadline(kind), status="open",
            answer=None))
        for key in keys:
            self.deps.tickets.mark(key, TicketMarker.escalated)
        project_id, epic_key = self._project_of(run_id)
        self.deps.events.append(project_id, epic_key, "alert",
                                {"alert_id": alert.id, "kind": kind.value, "run_id": run_id,
                                 "tickets": keys, "deadline": alert.deadline.isoformat()},
                                ACTOR)
        self._notify(alert)
        return alert

    def _notify(self, alert: Alert) -> None:
        if not (self.deps.policy.features.notifications and self.deps.notifier):
            return
        try:
            self.deps.notifier(alert)
        except Exception as exc:     # a failed notification never breaks the run
            log.warning("notification failed: %s", type(exc).__name__)

    # ---- close ---------------------------------------------------------------------
    def _closed(self, alert: Alert, how: str) -> Alert:
        for key in tickets_of(alert):
            still_open = any(key in tickets_of(a) for a in self.deps.alerts.list_open()
                             if a.id != alert.id)
            if not still_open:
                self.deps.tickets.mark(key, TicketMarker.escalated, on=False)
        project_id, epic_key = self._project_of(alert.run_id)
        self.deps.events.append(project_id, epic_key, f"alert_{how}",
                                {"alert_id": alert.id, "kind": alert.kind.value,
                                 "run_id": alert.run_id, "answer": alert.answer}, ACTOR)
        return alert

    def _enqueue_resume(self, alert: Alert) -> None:
        if alert.kind == AlertKind.low_pass_rate:
            return                     # notification only: nothing is waiting
        self.deps.jobs.enqueue(JobKind.resume, {"run_id": alert.run_id, "alert_id": alert.id,
                                                "answer": alert.answer})

    def answer(self, alert_id: str, answer: str, *, enqueue: bool = True) -> Alert:
        """An operator's answer (from the web app): close the alert and resume the run."""
        alert = self._closed(self.deps.alerts.answer(alert_id, answer), "answered")
        if enqueue:
            self._enqueue_resume(alert)
        return alert

    def ensure_closed(self, alert_id: str, answer: str) -> Alert:
        """After a resume: the alert is answered, or answered now with the resume value."""
        alert = self.deps.alerts.get(alert_id)
        if alert is not None and alert.status == "open":
            alert = self.answer(alert_id, answer, enqueue=False)
        return alert

    def sweep(self, now: datetime | None = None) -> list[Alert]:
        """Apply the safe default to every open alert past its deadline."""
        done = []
        for due in self.deps.alerts.due(now or self.deps.clock()):
            alert = self._closed(self.deps.alerts.default(due.id), "defaulted")
            self._enqueue_resume(alert)
            done.append(alert)
        return done

    # ---- the three kinds -----------------------------------------------------------
    def provider_pause(self, rc: RunContext, exc: Exception) -> str:
        """Alert 4: pause the whole run at this checkpoint until an answer arrives."""
        from langgraph.types import interrupt

        alert = self.raise_alert(
            rc.run_id, AlertKind.provider_failure, severity=Severity.P0,
            question=f"The LLM provider failed ({type(exc).__name__}). Retry when it is "
                     "back, or deliver a partial result?",
            evidence="The gateway raised a fatal provider error (authentication, quota or "
                     "an unknown model); no LLM call is possible.",
            options=[RETRY, DELIVER_PARTIAL], default_option=DELIVER_PARTIAL,
            ticket_keys=[rc.epic_key])
        self.deps.runs.set_status(rc.run_id, RunStatus.waiting_human)
        answer = interrupt({"alert_id": alert.id, "kind": alert.kind.value})
        self.ensure_closed(alert.id, str(answer))
        return str(answer)

    def ambiguity(self, rc: RunContext, question: ClarifyingQuestion,
                  story_keys: list[str]) -> Alert:
        """Alert 7 for one blocking, high-impact analyst question."""
        return self.raise_alert(
            rc.run_id, AlertKind.high_impact_ambiguity, question=question.text,
            evidence="The analyst marked this question blocking with high impact "
                     "(personal data, payments, access control or a contradiction). "
                     f"Default (most restrictive): {question.default_answer}",
            default_option=question.default_answer, ticket_keys=story_keys)

    def low_pass_rate(self, rc: RunContext, pass_rate: float, threshold: float) -> Alert:
        """Alert 10 at delivery: notification only."""
        return self.raise_alert(
            rc.run_id, AlertKind.low_pass_rate, severity=Severity.P2,
            question=f"Acceptance-criteria pass rate {pass_rate:.0%} is below "
                     f"{threshold:.0%}. The delivery is labelled needs_review.",
            evidence="Criteria coverage of the final test run.",
            options=[ACCEPT, NEEDS_REVIEW], default_option=NEEDS_REVIEW,
            ticket_keys=[rc.epic_key])


__all__ = ["ACCEPT", "DELIVER_PARTIAL", "NEEDS_REVIEW", "RETRY", "AlertService",
           "affected_stories", "fingerprint", "tickets_of"]
