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
