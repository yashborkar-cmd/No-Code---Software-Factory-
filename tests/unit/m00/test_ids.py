"""T00-09: ids, project keys and ticket keys."""

import pytest

from factory.core.errors import ContractError
from factory.core.ids import (
    new_id,
    parse_ticket_key,
    suggest_project_key,
    ticket_key,
    validate_project_key,
)


def test_new_id_is_unique_hex() -> None:
    ids = {new_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(len(i) == 32 and int(i, 16) >= 0 for i in ids)


@pytest.mark.parametrize("key", ["LM", "ABC", "ABCDE"])
def test_valid_project_keys(key: str) -> None:
    assert validate_project_key(key) == key


@pytest.mark.parametrize("key", ["L", "ABCDEF", "lm", "L1", "L-M", "", None])
def test_invalid_project_keys(key) -> None:
    with pytest.raises(ContractError):
        validate_project_key(key)


def test_ticket_keys_round_trip() -> None:
    assert ticket_key("LM", 6) == "LM-6"
    assert parse_ticket_key("LM-6") == ("LM", 6)
    for bad in ("LM-0", "LM-", "lm-1", "LM6", "LM-01"):
        with pytest.raises(ContractError):
            parse_ticket_key(bad)


def test_suggest_project_key() -> None:
    assert suggest_project_key("Leave management") == "LM"
    assert suggest_project_key("billing") == "BIL"
    assert suggest_project_key("x") == "PRJ"
    assert suggest_project_key("a b c d e f g") == "ABCDE"
