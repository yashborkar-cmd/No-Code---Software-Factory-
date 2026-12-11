"""T00-22 / AC-M00-12, AC-M00-13: the deterministic redactor."""

from pathlib import Path

import pytest
import yaml

from factory.core.policy import RedactionPolicy
from factory.core.redaction import fingerprint, redact, scan, shannon_entropy
from factory.schemas import SecretKind

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "redaction"
SECRET_FILES = sorted((FIXTURES / "secrets").glob("*.yaml"))
CLEAN_FILES = sorted((FIXTURES / "clean").iterdir())
NO_SETTINGS: tuple[str, ...] = ()


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", SECRET_FILES, ids=lambda p: p.stem)
def test_ac_m00_12_finds_and_replaces_every_sample(path: Path) -> None:
    sample = load(path)
    policy = RedactionPolicy(**sample.get("policy", {}))
    result = redact(sample["text"], "file", path=path.name, policy=policy,
                    secret_values=NO_SETTINGS)
    assert sample["kind"] in {f.kind.value for f in result.findings}
    findings_json = "".join(f.model_dump_json() for f in result.findings)
    for value in sample["secrets"]:
        assert value not in result.text
        assert value not in findings_json
        assert value not in result.model_dump_json()
    assert "[REDACTED:" in result.text
    for finding in result.findings:
        assert finding.placeholder in result.text
        assert finding.path == path.name and finding.location == "file"


@pytest.mark.parametrize("path", CLEAN_FILES, ids=lambda p: p.name)
def test_ac_m00_12_clean_samples_have_no_findings(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert scan(text, "file", secret_values=NO_SETTINGS) == []
    assert redact(text, "file", secret_values=NO_SETTINGS).text == text


def test_ac_m00_12_all_samples_in_one_prompt() -> None:
    samples = [load(p) for p in SECRET_FILES]
    policy = RedactionPolicy(pii=True, extra_patterns=["ACME-INTERNAL-[A-Z0-9]{8}"])
    text = "\n\n".join(s["text"] for s in samples)
    result = redact(text, "prompt", policy=policy, secret_values=NO_SETTINGS)
    for sample in samples:
        for value in sample["secrets"]:
            assert value not in result.text
    assert {f.kind.value for f in result.findings} == {k.value for k in SecretKind}


def test_ac_m00_13_stable_mapping_across_calls() -> None:
    mapping: dict[str, str] = {}
    key_a = "sk-FAKEaaaaBBBBccccDDDD0123456789"
    key_b = "sk-FAKEzzzzYYYYxxxxWWWW9876543210"
    first = redact(f"use {key_a}", "prompt", mapping=mapping, secret_values=NO_SETTINGS)
    second = redact(f"again {key_b} and {key_a}", "prompt", mapping=mapping,
                    secret_values=NO_SETTINGS)
    placeholder_a = first.findings[0].placeholder
    assert second.findings[1].placeholder == placeholder_a
    assert second.findings[0].placeholder != placeholder_a
    assert second.text == "again [REDACTED:api_key_2] and [REDACTED:api_key_1]"
    for value in (key_a, key_b):
        assert value not in repr(mapping)
    assert set(mapping) == {fingerprint(key_a), fingerprint(key_b)}


def test_same_value_twice_in_one_call_same_placeholder() -> None:
    key = "sk-FAKEaaaaBBBBccccDDDD0123456789"
    result = redact(f"{key}\n{key}", "prompt", secret_values=NO_SETTINGS)
    assert result.text == "[REDACTED:api_key_1]\n[REDACTED:api_key_1]"
    assert [f.line for f in result.findings] == [1, 2]


def test_settings_secret_values_always_redacted() -> None:
    value = "plain-looking-value-42"
    result = redact(f"the key is {value}.", "log", secret_values=[value])
    assert value not in result.text
    assert result.findings[0].kind == SecretKind.api_key


def test_short_setting_values_not_searched() -> None:
    assert redact("a test value", "log", secret_values=["test"]).findings == []


def test_pii_off_by_default() -> None:
    text = "mail jane.doe@example.com or call +1 415 555 0134"
    assert scan(text, "request", secret_values=NO_SETTINGS) == []
    kinds = {f.kind for f in scan(text, "request", policy=RedactionPolicy(pii=True),
                                  secret_values=NO_SETTINGS)}
    assert kinds == {SecretKind.email, SecretKind.phone}


def test_allow_patterns_suppress() -> None:
    text = 'smtp_password = "Sunset-Lake-2026"'
    assert scan(text, "file", secret_values=NO_SETTINGS)
    policy = RedactionPolicy(allow_patterns=["^Sunset-Lake-"])
    assert scan(text, "file", policy=policy, secret_values=NO_SETTINGS) == []


def test_extra_pattern_named_group() -> None:
    policy = RedactionPolicy(extra_patterns=[r"employee=(?P<secret>E\d{6})"])
    result = redact("employee=E123456 ok", "file", policy=policy, secret_values=NO_SETTINGS)
    assert result.text == "employee=[REDACTED:custom_1] ok"


def test_entropy_check() -> None:
    assert shannon_entropy("") == 0
    assert shannon_entropy("aaaa") == 0
    assert shannon_entropy("q8Zt3vN1xL0pR7wK2mY5sB9dF4hJ6gTc") > 4.0
    low = 'auth_token = "provider"'
    high = 'auth_token = "q8Zt3vN1xL0pR7wK2mY5sB9dF4hJ6gTc"'
    assert scan(low, "file", secret_values=NO_SETTINGS) == []
    assert scan(high, "file", secret_values=NO_SETTINGS)[0].kind == SecretKind.high_entropy
    strict = RedactionPolicy(entropy_threshold=6.0)
    assert scan(high, "file", policy=strict, secret_values=NO_SETTINGS)[0].kind == \
        SecretKind.api_key  # letters and digits: still a credential-looking literal


@pytest.mark.parametrize("text", [
    'password = os.environ["DB_PASSWORD"]',
    "password = process.env.DB_PASSWORD",
    'password = "${DB_PASSWORD}"',
    'password = "<placeholder>"',
    'password = "changeme"',
    'api_key = "xxxxxxxxxxxx"',
    'token = ""',
    "password = new_password_value",
    "Authorization: Bearer <token>",
    "postgresql://user:${DB_PASS}@localhost/db",
    'password = "[REDACTED:password_1]"',
])
def test_references_and_placeholders_not_flagged(text: str) -> None:
    assert scan(text, "file", secret_values=NO_SETTINGS) == []


def test_redaction_is_idempotent() -> None:
    sample = load(FIXTURES / "secrets" / "password.yaml")
    once = redact(sample["text"], "file", secret_values=NO_SETTINGS)
    twice = redact(once.text, "file", secret_values=NO_SETTINGS)
    assert twice.text == once.text and twice.findings == []


def test_private_key_keeps_markers() -> None:
    sample = load(FIXTURES / "secrets" / "private_key.yaml")
    result = redact(sample["text"], "file", secret_values=NO_SETTINGS)
    assert "-----BEGIN RSA PRIVATE KEY-----" in result.text
    assert "[REDACTED:private_key_1]" in result.text


def test_findings_hold_fingerprints_not_values() -> None:
    key = "sk-FAKEaaaaBBBBccccDDDD0123456789"
    finding = scan(f"x {key}", "prompt", secret_values=NO_SETTINGS)[0]
    assert finding.fingerprint == fingerprint(key)
    assert len(finding.fingerprint) == 12
    assert key not in finding.model_dump_json()


def test_matches_do_not_cross_lines() -> None:
    text = "LLM_API_KEY=\nNEXT_LINE=hello-world-42\nBearer\nAuthorizationHeaderValue1"
    assert scan(text, "file", secret_values=NO_SETTINGS) == []
