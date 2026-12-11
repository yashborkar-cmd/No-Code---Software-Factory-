"""T00-06 / AC-M00-04: key=value logging with a redacting filter."""

import io
import logging

import pytest

from factory.core.logging import KeyValueFormatter, RedactingFilter, setup_logging

FAKE_KEY = "sk-test-FAKE0123456789abcdefFAKE"


@pytest.fixture
def capture() -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingFilter(secret_values=lambda: [FAKE_KEY]))
    handler.setFormatter(KeyValueFormatter())
    logger = logging.getLogger("test.m00.logging")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    return logger, stream


def test_ac_m00_04_key_not_in_message(capture) -> None:
    logger, stream = capture
    logger.info("calling provider with key %s", FAKE_KEY)
    out = stream.getvalue()
    assert FAKE_KEY not in out
    assert "calling provider with key" in out


def test_ac_m00_04_key_not_in_exception_trace(capture) -> None:
    logger, stream = capture
    try:
        raise RuntimeError(f"auth failed for {FAKE_KEY}")
    except RuntimeError:
        logger.exception("provider error")
    out = stream.getvalue()
    assert "RuntimeError" in out
    assert FAKE_KEY not in out


def test_ac_m00_04_key_not_in_extra_fields(capture) -> None:
    logger, stream = capture
    logger.info("x", extra={"fields": {"header": f"Bearer {FAKE_KEY}"}})
    assert FAKE_KEY not in stream.getvalue()


def test_structured_fields(capture) -> None:
    logger, stream = capture
    logger.info("claimed task", extra={"run_id": "r1", "ticket_key": "LM-6", "agent": "developer",
                                       "fields": {"slot": 2}})
    line = stream.getvalue().strip()
    assert "level=INFO" in line
    assert 'msg="claimed task"' in line
    assert "run_id=r1" in line
    assert "ticket_key=LM-6" in line
    assert "agent=developer" in line
    assert "slot=2" in line


def test_setup_logging_is_idempotent() -> None:
    setup_logging("DEBUG")
    setup_logging("DEBUG")
    root = logging.getLogger()
    ours = [h for h in root.handlers if getattr(h, "_factory_handler", False)]
    assert len(ours) == 1
    assert any(isinstance(f, RedactingFilter) for f in ours[0].filters)


def test_ac_m00_04_filter_uses_redactor_patterns(capture) -> None:
    logger, stream = capture
    token = "ghp_FAKE0123456789abcdefghijklmnopqrstuv"
    logger.warning("clone failed with token %s", token)
    logger.info('config: smtp_password = "Sunset-Lake-2026"')
    out = stream.getvalue()
    assert token not in out and "Sunset-Lake-2026" not in out
    assert "[REDACTED:api_key_1]" in out
    assert "[REDACTED:password_1]" in out


def test_ac_m00_04_settings_key_redacted_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from factory.core import settings as settings_module

    monkeypatch.setenv("LLM_API_KEY", "plain-looking-value-42")
    settings_module.get_settings.cache_clear()
    try:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(RedactingFilter())
        handler.setFormatter(KeyValueFormatter())
        logger = logging.getLogger("test.m00.logging.default")
        logger.handlers = [handler]
        logger.propagate = False
        logger.error("provider said: bad key plain-looking-value-42")
        assert "plain-looking-value-42" not in stream.getvalue()
    finally:
        settings_module.get_settings.cache_clear()


def test_ac_m00_04_redactor_failure_withholds_text(capture,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from factory.core import logging as factory_logging

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(factory_logging, "redact", broken)
    logger, stream = capture
    logger.info("secret %s", FAKE_KEY)
    out = stream.getvalue()
    assert FAKE_KEY not in out
    assert "withheld" in out
