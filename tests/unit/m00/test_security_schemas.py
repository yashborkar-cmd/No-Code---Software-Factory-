"""T00-20 / AC-M00-02: security schemas, redaction policy section, optional fields."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from factory.core.errors import ConfigError
from factory.core.policy import load_policy
from factory.schemas import (
    ProjectProfile,
    RedactionResult,
    RedactionSummary,
    SecretFinding,
    SecretKind,
    UsageRecord,
)
from factory.storage.repos.usage import UsageRepo

REAL_POLICY = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
NOW = datetime(2026, 12, 11, tzinfo=UTC)


def finding(kind: str = "api_key", n: int = 1) -> SecretFinding:
    return SecretFinding(kind=kind, location="file", path="app/settings.py", line=3,
                         fingerprint="0123456789ab", placeholder=f"[REDACTED:{kind}_{n}]")


def test_ac_m00_02_security_fields() -> None:
    assert {k.value for k in SecretKind} == {
        "api_key", "private_key", "jwt", "bearer_token", "connection_string", "password",
        "high_entropy", "email", "phone", "custom"}
    assert set(SecretFinding.model_fields) == {"kind", "location", "path", "line",
                                               "fingerprint", "placeholder"}
    assert set(RedactionResult.model_fields) == {"text", "findings"}
    assert set(RedactionSummary.model_fields) == {"counts", "findings"}


@pytest.mark.parametrize("model", [
    finding(),
    RedactionResult(text="key=[REDACTED:api_key_1]", findings=[finding()]),
    RedactionSummary.of([finding(), finding("jwt"), finding()]),
], ids=lambda m: type(m).__name__)
def test_ac_m00_02_security_round_trip(model) -> None:
    assert type(model).model_validate_json(model.model_dump_json()) == model


def test_summary_counts() -> None:
    assert RedactionSummary.of([finding(), finding("jwt"), finding()]).counts == \
        {"api_key": 2, "jwt": 1}


@pytest.mark.parametrize("bad", [{"fingerprint": "XYZ"}, {"fingerprint": "0123456789abc"},
                                 {"placeholder": "***"}, {"placeholder": "[REDACTED:sk-abc]"}])
def test_finding_validation(bad) -> None:
    data = finding().model_dump() | bad
    with pytest.raises(ValidationError):
        SecretFinding(**data)


def test_optional_fields_keep_old_data_valid() -> None:
    old_profile = {
        "project_id": "p1", "fingerprint": "sha", "language": "python", "framework": None,
        "package_manager": None, "install_command": None, "build_command": None,
        "test_command": None, "start_command": None, "entry_points": [], "file_count": 0,
        "outline": "", "symbol_index_path": "", "database": None, "baseline": None,
        "mode": "full", "created_at": NOW.isoformat()}
    assert ProjectProfile.model_validate(old_profile).secret_findings == []
    with_findings = ProjectProfile.model_validate(old_profile | {
        "secret_findings": [finding().model_dump()]})
    assert with_findings.secret_findings[0].kind == SecretKind.api_key
    old_usage = {
        "id": "u1", "run_id": None, "ticket_key": None, "agent": "qa", "model": "m",
        "attempt": 1, "input_tokens": None, "output_tokens": None, "token_source": "unknown",
        "cost_usd": None, "cost_source": "unknown", "latency_ms": 1, "cache_hit": False,
        "status": "ok", "error_type": None, "created_at": NOW.isoformat()}
    assert UsageRecord.model_validate(old_usage).redactions == 0


def test_usage_redactions_stored(tmp_db) -> None:
    repo = UsageRepo(tmp_db)
    repo.record(UsageRecord(id="u1", run_id="r", ticket_key=None, agent="qa", model="m",
                            attempt=1, input_tokens=1, output_tokens=1, token_source="provider",
                            cost_usd=None, cost_source="unknown", latency_ms=1, cache_hit=False,
                            status="ok", error_type=None, created_at=NOW, redactions=3))
    assert repo.for_run("r")[0].redactions == 3


def test_redaction_policy_section() -> None:
    policy = load_policy(REAL_POLICY)
    r = policy.redaction
    assert (r.pii, r.entropy_threshold, r.min_secret_len) == (False, 4.0, 8)
    assert r.extra_patterns == [] and r.allow_patterns == []


def test_redaction_section_optional_and_regex_checked(tmp_path: Path) -> None:
    data = yaml.safe_load(REAL_POLICY.read_text(encoding="utf-8"))
    del data["redaction"]
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert load_policy(path).redaction.entropy_threshold == 4.0
    data["redaction"] = {"extra_patterns": ["(unclosed"]}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_policy(path)
