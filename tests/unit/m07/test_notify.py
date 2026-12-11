"""T07-07 (AC-M07-06): Slack and email notifications through mocked transports."""

from __future__ import annotations

import json
import logging
import smtplib
from datetime import UTC, datetime

import httpx

from factory.core.settings import get_settings
from factory.delivery import build_delivery
from factory.delivery.notify import (
    EmailNotifier,
    MultiNotifier,
    NullNotifier,
    SlackNotifier,
    build_notifier,
    clean,
)
from factory.schemas.alerts import Alert
from factory.schemas.runs import Delivery

from .conftest import FAKE_KEY, make_run, passing, with_features

HOOK = "https://hooks.slack.invalid/services/T000/B000/SECRETHOOKVALUE"


def an_alert(**over) -> Alert:
    data = dict(id="al1", run_id="r1", ticket_key="LM-3", kind="low_pass_rate",
                severity="P1", question="Pass rate is 50%. Deliver anyway?",
                evidence="tests/test_x.py::test_a failed\n```python\nsecret_code()\n```",
                options=["deliver", "stop"], default_option="deliver",
                deadline=datetime(2026, 5, 1, 12, 30, tzinfo=UTC), status="open", answer=None)
    data.update(over)
    return Alert(**data)


def a_delivery(**over) -> Delivery:
    data = dict(run_id="r1", preview_url="http://127.0.0.1:18080", zip_path="z",
                report_path="r.md", pass_rate=0.5, labels=["needs_review"], branch=None,
                pr_url=None)
    data.update(over)
    return Delivery(**data)


class Hook:
    def __init__(self, status=200, error: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self.status, self.error = status, error

    def __call__(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return httpx.Response(self.status, text="ok")

    @property
    def transport(self):
        return httpx.MockTransport(self)


class FakeSMTP:
    instances: list[FakeSMTP] = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.sent, self.login_args, self.tls = host, port, [], None, False
        FakeSMTP.instances.append(self)
        if FakeSMTP.fail:
            raise FakeSMTP.fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.tls = True

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, message):
        self.sent.append(message)


def reset_smtp():
    FakeSMTP.instances, FakeSMTP.fail = [], None


# ---- Slack ---------------------------------------------------------------------------------

def test_ac_m07_06_slack_alert_payload(monkeypatch):
    monkeypatch.setenv("FACTORY_BASE_URL", "http://factory.example:8000/")
    hook = Hook()
    SlackNotifier(HOOK, transport=hook.transport).alert(an_alert())
    (request,) = hook.requests
    assert str(request.url) == HOOK and request.method == "POST"
    body = json.loads(request.content)
    text = body["text"]
    assert "low pass rate (alert 10)" in text
    assert "Pass rate is 50%. Deliver anyway?" in text
    assert "Default if nobody answers: deliver" in text
    assert "Deadline: 2026-05-01 12:30 UTC" in text
    assert "http://factory.example:8000/alerts/al1" in text
    assert [b["type"] for b in body["blocks"]] == ["header", "section", "context"]
    assert "secret_code" not in json.dumps(body)              # evidence and code never sent


def test_ac_m07_06_slack_delivery_payload():
    hook = Hook()
    SlackNotifier(HOOK, transport=hook.transport).delivery(a_delivery(), "LM-1: Add notes")
    text = json.loads(hook.requests[0].content)["text"]
    assert "Delivery ready" in text and "LM-1: Add notes" in text
    assert "50%" in text and "needs_review" in text and "http://127.0.0.1:18080" in text
    assert "/runs/r1/delivery" in text


def test_messages_never_carry_secrets_or_code():
    hook = Hook()
    alert = an_alert(question=f"Use the key `{FAKE_KEY}`?\n```py\nprint(1)\n```")
    SlackNotifier(HOOK, transport=hook.transport).alert(alert)
    sent = hook.requests[0].content.decode()
    assert FAKE_KEY not in sent and "print(1)" not in sent
    assert len(clean("x " * 500)) <= 300


# ---- email ---------------------------------------------------------------------------------

def test_ac_m07_06_email_alert_payload():
    reset_smtp()
    EmailNotifier(host="smtp.example.invalid", port=587, sender="factory@example.invalid",
                  to="team@example.invalid", user="u", password="p",
                  smtp_factory=FakeSMTP).alert(an_alert())
    (smtp,) = FakeSMTP.instances
    assert (smtp.host, smtp.port, smtp.tls, smtp.login_args) == (
        "smtp.example.invalid", 587, True, ("u", "p"))
    (mail,) = smtp.sent
    assert mail["To"] == "team@example.invalid" and mail["From"] == "factory@example.invalid"
    assert mail["Subject"] == "[Software Factory] Factory needs a decision: low pass rate"
    body = mail.get_content()
    assert "Default if nobody answers: deliver" in body and "/alerts/al1" in body
    assert "secret_code" not in body


def test_email_without_login_or_tls_on_plain_port():
    reset_smtp()
    EmailNotifier(host="h", port=25, sender="a@b.invalid", to="c@d.invalid",
                  smtp_factory=FakeSMTP).delivery(a_delivery(), "t")
    (smtp,) = FakeSMTP.instances
    assert not smtp.tls and smtp.login_args is None and "Delivery ready" in smtp.sent[0][
        "Subject"]


# ---- failures are logged and ignored -------------------------------------------------------

def test_ac_m07_06_transport_errors_are_logged_and_ignored(caplog):
    caplog.set_level(logging.DEBUG)
    for hook in (Hook(error=httpx.ConnectError("boom " + HOOK)), Hook(status=500)):
        SlackNotifier(HOOK, transport=hook.transport).alert(an_alert())
        SlackNotifier(HOOK, transport=hook.transport).delivery(a_delivery(), "t")
    reset_smtp()
    FakeSMTP.fail = smtplib.SMTPConnectError(421, "down")
    EmailNotifier(host="h", sender="a@b.invalid", to="c@d.invalid",
                  smtp_factory=FakeSMTP).alert(an_alert())
    assert "notification failed" in caplog.text
    assert "SECRETHOOKVALUE" not in caplog.text and HOOK not in caplog.text
    reset_smtp()


def test_one_failing_channel_does_not_stop_the_other():
    reset_smtp()
    bad = SlackNotifier(HOOK, transport=Hook(status=500).transport)
    good = EmailNotifier(host="h", sender="a@b.invalid", to="c@d.invalid",
                         smtp_factory=FakeSMTP)
    MultiNotifier([bad, good]).alert(an_alert())
    assert len(FakeSMTP.instances) == 1 and FakeSMTP.instances[0].sent


def test_notifier_is_callable_like_deps_notifier():
    hook = Hook()
    SlackNotifier(HOOK, transport=hook.transport)(an_alert())
    assert len(hook.requests) == 1


# ---- configuration -------------------------------------------------------------------------

def test_build_notifier_follows_the_flag_and_the_environment(deps, monkeypatch):
    hook = Hook()
    monkeypatch.setenv("SLACK_WEBHOOK_URL", HOOK)
    get_settings.cache_clear()
    assert isinstance(build_notifier(deps.policy), NullNotifier)             # flag off
    with_features(deps, notifications=True)
    built = build_notifier(deps.policy, transport=hook.transport)
    assert isinstance(built, SlackNotifier) and HOOK not in repr(built)
    monkeypatch.setenv("ALERT_EMAIL_SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("ALERT_EMAIL_TO", "team@example.invalid")
    monkeypatch.setenv("ALERT_EMAIL_FROM", "factory@example.invalid")
    get_settings.cache_clear()
    assert isinstance(build_notifier(deps.policy), MultiNotifier)
    monkeypatch.delenv("SLACK_WEBHOOK_URL")
    monkeypatch.delenv("ALERT_EMAIL_SMTP_HOST")
    get_settings.cache_clear()
    assert isinstance(build_notifier(deps.policy), NullNotifier)             # nothing set


# ---- the delivery hand-off -----------------------------------------------------------------

class Recorder:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def delivery(self, delivery, title):
        if self.error:
            raise self.error
        self.sent.append((delivery.run_id, title))

    def __call__(self, alert):
        return None


def test_build_delivery_sends_a_summary_only_when_the_flag_is_on(deps):
    run, state = make_run(deps)
    state["test_report"] = passing()
    deps.notifier = Recorder()
    build_delivery(run.id, state, deps)
    assert deps.notifier.sent == []
    with_features(deps, notifications=True)
    build_delivery(run.id, state, deps)
    assert deps.notifier.sent and deps.notifier.sent[0][0] == run.id


def test_a_failing_notifier_never_breaks_the_delivery(deps):
    with_features(deps, notifications=True)
    deps.notifier = Recorder(error=RuntimeError("smtp exploded"))
    run, state = make_run(deps)
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    assert delivery.zip_path and deps.deliveries.get(run.id) == delivery
