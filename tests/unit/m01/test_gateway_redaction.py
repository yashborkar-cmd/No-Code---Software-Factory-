"""T01-16a: redaction is the gateway's final checkpoint (AC-M01-16)."""

import logging
from pathlib import Path

import pytest
import yaml

from factory.core.redaction import redact
from factory.llm.cache import ResponseCache
from factory.llm.gateway import Gateway
from factory.llm.providers.mock import MockConfig, MockProvider
from factory.schemas import Project, ProjectSource, Run, utcnow
from factory.schemas.llm import Message
from factory.storage.repos import CacheRepo, EventLog, ProjectRepo, RunRepo, TicketRepo, UsageRepo
from tests.unit.m01.conftest import REPO, make_policy, make_request

SECRETS_DIR = REPO / "fixtures" / "redaction" / "secrets"
SAMPLES = [yaml.safe_load(p.read_text(encoding="utf-8"))
           for p in sorted(SECRETS_DIR.glob("*.yaml"))]
RAW_VALUES = [v for s in SAMPLES for v in s["secrets"]]
EXTRA = [p for s in SAMPLES for p in s.get("policy", {}).get("extra_patterns", [])]
POLICY = make_policy(redaction={"pii": True, "extra_patterns": EXTRA})
ALL_TEXT = "\n".join(s["text"] for s in SAMPLES)
SETTINGS_KEY = "competition-key-FAKE-9f8e7d6c5b4a"


@pytest.fixture
def run_db(db):
    now = utcnow()
    ProjectRepo(db).create(Project(id="p1", key="LM", name="Leave", created_at=now,
                                   source=ProjectSource(kind="new")))
    RunRepo(db).create(Run(id="run-1", project_id="p1", epic_key="LM-1", strategy="adaptive",
                           preset="balanced", status="running", stop_reason=None,
                           started_at=now, finished_at=None))
    return db


def gateway(provider, models, fake_time, db, secret_values=()):
    return Gateway(provider, policy=POLICY, models=models,
                   cache=ResponseCache(CacheRepo(db)), usage=UsageRepo(db), events=EventLog(db),
                   tickets=TicketRepo(db), runs=RunRepo(db),
                   secret_values=lambda: list(secret_values),
                   sleep=fake_time.sleep, clock=fake_time.clock)


def dump_db(db) -> str:
    rows = []
    for table in ("llm_cache", "usage_records", "ticket_events"):
        rows += [repr(tuple(r)) for r in db.execute(f"SELECT * FROM {table}").fetchall()]
    return "\n".join(rows)


async def test_ac_m01_16_every_secret_sample_reaches_the_provider_as_placeholders(
        make_mock, models, fake_time, run_db, caplog):
    caplog.set_level(logging.DEBUG)
    mock = make_mock()
    request = make_request(ALL_TEXT, messages=[
        Message(role="system", content="Context:\n" + ALL_TEXT),
        Message(role="user", content=ALL_TEXT)])
    await gateway(mock, models, fake_time, run_db).call(request)

    [received] = mock.received
    sent = "\n".join(m.content for m in received.messages)
    assert "[REDACTED:" in sent
    for value in RAW_VALUES:
        assert value not in sent

    expected = 2 * len(redact(ALL_TEXT, "prompt", policy=POLICY.redaction,
                              secret_values=[]).findings)
    assert expected >= 2 * len(SAMPLES)
    [row] = UsageRepo(run_db).for_run("run-1")
    assert row.redactions == expected

    events = [e for e in EventLog(run_db).since("p1") if e.kind == "redaction"]
    assert events and all(set(e.data) == {"kind", "placeholder"} for e in events)
    assert len(events) == len({e.data["placeholder"] for e in events})  # each announced once
    kinds = {e.data["kind"] for e in events}
    assert {s["kind"] for s in SAMPLES} <= kinds

    stored = dump_db(run_db) + caplog.text
    for value in RAW_VALUES:
        assert value not in stored


async def test_ac_m01_16_placeholders_stable_across_calls_in_a_run(make_mock, models,
                                                                    fake_time, run_db):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, run_db)
    secret = 'db_password = "Sunset-Lake-2026"'
    await gw.call(make_request(f"first {secret}", cache_policy="never"))
    await gw.call(make_request(f"second {secret}", cache_policy="never"))
    first, second = (r.messages[-1].content for r in mock.received)
    assert first.split(" ", 1)[1] == second.split(" ", 1)[1]
    events = [e for e in EventLog(run_db).since("p1") if e.kind == "redaction"]
    assert len(events) == 1


async def test_ac_m01_16_cache_key_uses_redacted_text(make_mock, models, fake_time, run_db):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, run_db)
    await gw.call(make_request('token = "sk-FAKEfakeFAKEfake0123456789abcd"'))
    await gw.call(make_request('token = "sk-FAKEfakeFAKEfake0123456789abcd"'))
    assert mock.calls == 1
    assert "sk-FAKE" not in dump_db(run_db)


async def test_ac_m01_16_settings_secret_in_response_is_replaced(models, fake_time, run_db,
                                                                tmp_path: Path):
    fixtures = tmp_path / "mock"
    (fixtures / "developer").mkdir(parents=True)
    (fixtures / "developer" / "default.yaml").write_text(
        f"response: 'use key {SETTINGS_KEY} here'\n", encoding="utf-8")
    mock = MockProvider(MockConfig(fixtures_dir=str(fixtures)))
    gw = gateway(mock, models, fake_time, run_db, secret_values=[SETTINGS_KEY])
    out = await gw.call(make_request(f"my key is {SETTINGS_KEY}"))
    assert SETTINGS_KEY not in mock.received[0].messages[-1].content
    assert SETTINGS_KEY not in out.content and "[REDACTED:" in out.content
    placeholder = out.content.split()[2]
    assert placeholder in mock.received[0].messages[-1].content  # same placeholder as prompt
    assert SETTINGS_KEY not in dump_db(run_db)


async def test_clean_text_has_no_redactions(make_mock, models, fake_time, run_db):
    await gateway(make_mock(), models, fake_time, run_db).call(
        make_request('token_source = "provider"\nkey = os.environ["LLM_API_KEY"]'))
    [row] = UsageRepo(run_db).for_run("run-1")
    assert row.redactions == 0
