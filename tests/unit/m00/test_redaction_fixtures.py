"""T00-21: the redaction fixtures cover every SecretKind and are well formed."""

from pathlib import Path

import yaml

from factory.schemas import SecretKind

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "redaction"


def load_samples() -> list[dict]:
    return [yaml.safe_load(p.read_text(encoding="utf-8"))
            for p in sorted((FIXTURES / "secrets").glob("*.yaml"))]


def test_one_sample_per_kind_at_least() -> None:
    kinds = {sample["kind"] for sample in load_samples()}
    assert kinds == {k.value for k in SecretKind}


def test_samples_well_formed() -> None:
    for sample in load_samples():
        assert set(sample) <= {"kind", "text", "secrets", "policy"}
        assert sample["secrets"]
        for value in sample["secrets"]:
            assert value in sample["text"]


def test_clean_samples_exist() -> None:
    assert len(list((FIXTURES / "clean").iterdir())) >= 5
