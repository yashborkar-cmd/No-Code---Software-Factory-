"""Notifications (flag `features.notifications`): alert messages and delivery summaries to
Slack (incoming webhook) and email (SMTP).

A failed notification is logged by type only (the webhook URL is a secret) and never raised,
so it can never break a run. Messages carry the kind, question, default, deadline and a link;
they never carry code, secrets or row data: free text is stripped of code blocks, passed
through the redactor and shortened.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, Protocol

import httpx

from factory.core.policy import Policy
from factory.core.redaction import redact
from factory.schemas.alerts import Alert
from factory.schemas.runs import Delivery

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://localhost:8000"
MAX_TEXT = 300
ALERT_NUMBER = {"provider_failure": 4, "high_impact_ambiguity": 7, "low_pass_rate": 10}
_CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`\n]{40,}`")


def clean(text: str) -> str:
    """Free text made safe for a message: no code blocks, no secrets, one short line."""
    text = _INLINE_CODE.sub("[code removed]", _CODE_BLOCK.sub("[code removed]", text))
    text = redact(" ".join(text.split()), "prompt").text
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


@contextmanager
def quiet_httpx() -> Iterator[None]:
    """httpx logs every request URL at INFO, and a Slack webhook URL is a secret."""
    logger = logging.getLogger("httpx")
    previous = logger.level
    logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        logger.setLevel(previous)


def base_url() -> str:
    return os.environ.get("FACTORY_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


@dataclass
class Message:
    subject: str
    lines: list[str]                  # plain lines, already clean
    link: str

    @property
    def text(self) -> str:
        return "\n".join([self.subject, *self.lines, self.link])


def alert_message(alert: Alert, link_base: str | None = None) -> Message:
    link = f"{link_base or base_url()}/alerts/{alert.id}"
    number = ALERT_NUMBER.get(alert.kind.value)
    kind = alert.kind.value.replace("_", " ")
    lines = [f"Kind: {kind}" + (f" (alert {number})" if number else ""),
             f"Question: {clean(alert.question)}",
             f"Default if nobody answers: {clean(alert.default_option)}",
             f"Deadline: {alert.deadline.strftime('%Y-%m-%d %H:%M UTC')}"]
    return Message(f"Factory needs a decision: {kind}", lines, link)


def delivery_message(delivery: Delivery, title: str, link_base: str | None = None) -> Message:
    link = f"{link_base or base_url()}/runs/{delivery.run_id}/delivery"
    rate = "no criteria" if delivery.pass_rate is None else f"{delivery.pass_rate:.0%}"
    labels = ", ".join(lb.value for lb in delivery.labels) or "none"
    lines = [f"Run: {clean(title)}", f"Criteria pass rate: {rate}", f"Labels: {labels}"]
    if delivery.preview_url:
        lines.append(f"Preview: {delivery.preview_url}")
    if delivery.pr_url:
        lines.append(f"Pull request: {delivery.pr_url}")
    return Message("Delivery ready", lines, link)


class Notifier(Protocol):
    def alert(self, alert: Alert) -> None: ...
    def delivery(self, delivery: Delivery, title: str) -> None: ...
    def __call__(self, alert: Alert) -> None: ...


class _Base:
    """`__call__` makes a notifier usable as M05's `Deps.notifier` (`Callable[[Alert], None]`)."""

    def _send(self, message: Message) -> None:
        raise NotImplementedError

    def _safe(self, message: Message) -> None:
        try:
            self._send(message)
        except Exception as exc:                  # never break a run; never log the URL
            log.warning("%s notification failed: %s", type(self).__name__, type(exc).__name__)

    def alert(self, alert: Alert) -> None:
        self._safe(alert_message(alert))

    def delivery(self, delivery: Delivery, title: str) -> None:
        self._safe(delivery_message(delivery, title))

    def __call__(self, alert: Alert) -> None:
        self.alert(alert)


class NullNotifier(_Base):
    def _send(self, message: Message) -> None:
        return None


@dataclass
class SlackNotifier(_Base):
    webhook_url: str = field(repr=False)
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 10.0

    def payload(self, message: Message) -> dict[str, Any]:
        return {
            "text": message.text,
            "blocks": [
                {"type": "header", "text": {"type": "plain_text", "text": message.subject}},
                {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(message.lines)}},
                {"type": "context", "elements": [
                    {"type": "mrkdwn", "text": f"<{message.link}|Open in the factory>"}]},
            ]}

    def _send(self, message: Message) -> None:
        with quiet_httpx(), httpx.Client(transport=self.transport,
                                         timeout=self.timeout_s) as client:
            response = client.post(self.webhook_url, json=self.payload(message))
        if response.status_code >= 300:
            raise RuntimeError(f"HTTP {response.status_code}")


@dataclass
class EmailNotifier(_Base):
    host: str
    sender: str
    to: str
    port: int = 25
    user: str | None = None
    password: str | None = field(default=None, repr=False)
    starttls: bool | None = None                  # default: on for port 587
    smtp_factory: Callable[..., Any] = smtplib.SMTP
    timeout_s: float = 10.0

    def build(self, message: Message) -> EmailMessage:
        mail = EmailMessage()
        mail["Subject"] = f"[Software Factory] {message.subject}"
        mail["From"], mail["To"] = self.sender, self.to
        mail.set_content(message.text)
        return mail

    def _send(self, message: Message) -> None:
        with self.smtp_factory(self.host, self.port, timeout=self.timeout_s) as smtp:
            if self.starttls if self.starttls is not None else self.port == 587:
                smtp.starttls()
            if self.user and self.password:
                smtp.login(self.user, self.password)
            smtp.send_message(self.build(message))


class MultiNotifier(_Base):
    def __init__(self, notifiers: list[_Base]) -> None:
        self.notifiers = notifiers

    def alert(self, alert: Alert) -> None:
        for notifier in self.notifiers:
            notifier.alert(alert)

    def delivery(self, delivery: Delivery, title: str) -> None:
        for notifier in self.notifiers:
            notifier.delivery(delivery, title)


def build_notifier(policy: Policy, settings: Any = None, *,
                   transport: httpx.BaseTransport | None = None,
                   smtp_factory: Callable[..., Any] | None = None) -> _Base:
    """Slack and/or email from the environment; a `NullNotifier` when the flag is off or
    nothing is configured."""
    if not policy.features.notifications:
        return NullNotifier()
    if settings is None:
        from factory.core.settings import get_settings

        settings = get_settings()
    notifiers: list[_Base] = []
    if settings.slack_webhook_url:
        notifiers.append(SlackNotifier(settings.slack_webhook_url.get_secret_value(),
                                       transport=transport))
    if settings.alert_email_smtp_host and settings.alert_email_to and settings.alert_email_from:
        password = settings.alert_email_smtp_password
        extra = {"smtp_factory": smtp_factory} if smtp_factory else {}
        notifiers.append(EmailNotifier(
            host=settings.alert_email_smtp_host, port=settings.alert_email_smtp_port or 25,
            sender=settings.alert_email_from, to=settings.alert_email_to,
            user=settings.alert_email_smtp_user,
            password=password.get_secret_value() if password else None, **extra))
    if not notifiers:
        return NullNotifier()
    return notifiers[0] if len(notifiers) == 1 else MultiNotifier(notifiers)


def notify_delivery(deps: Any, delivery: Delivery, *, title: str) -> None:
    """Send the delivery summary when `features.notifications` is on. Never raises."""
    try:
        if not deps.policy.features.notifications:
            return
        notifier = deps.notifier if hasattr(deps.notifier, "delivery") else build_notifier(
            deps.policy)
        notifier.delivery(delivery, title)
    except Exception as exc:
        log.warning("delivery notification failed: %s", type(exc).__name__)


__all__ = ["EmailNotifier", "MultiNotifier", "NullNotifier", "SlackNotifier", "alert_message",
           "build_notifier", "clean", "delivery_message", "notify_delivery"]
