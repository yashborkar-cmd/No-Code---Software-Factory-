"""T01-02: extract_json and repair_prompt (AC-M01-09)."""

import pytest
from pydantic import BaseModel

from factory.core.errors import ParseError
from factory.llm.parsing import JSONParseError, extract_json, repair_prompt


class Item(BaseModel):
    name: str
    count: int
    tags: list[str] = []


def test_ac_m01_09_fenced_json():
    text = 'Here you go:\n```json\n{"name": "a", "count": 2}\n```\nThanks.'
    assert extract_json(text, Item) == Item(name="a", count=2)


def test_ac_m01_09_fenced_json_wins_over_earlier_braces():
    text = 'Example {not this}\n```json\n{"name": "b", "count": 1}\n```'
    assert extract_json(text, Item).name == "b"


def test_ac_m01_09_bare_json_with_prose_around():
    text = 'Sure! The result is {"name": "x}", "count": 3, "tags": ["{a}"]} - hope it helps {}'
    item = extract_json(text, Item)
    assert item == Item(name="x}", count=3, tags=["{a}"])


def test_ac_m01_09_trailing_commas_and_comments():
    text = """```json
{
  // the name
  "name": "c", /* inline */
  "count": 4,
  "tags": ["a", "b",],
}
```"""
    assert extract_json(text, Item) == Item(name="c", count=4, tags=["a", "b"])


def test_ac_m01_09_comment_markers_inside_strings_are_kept():
    item = extract_json('{"name": "http://x/*y*/,]", "count": 1}', Item)
    assert item.name == "http://x/*y*/,]"


def test_ac_m01_09_no_json_reports_useful_error():
    with pytest.raises(ParseError) as info:
        extract_json("I cannot do that.", Item)
    assert "no JSON object" in str(info.value)


def test_ac_m01_09_syntax_error_reports_position():
    with pytest.raises(JSONParseError) as info:
        extract_json('```json\n{"name": "a" "count": 1}\n```', Item)
    assert "line 1" in info.value.errors[0]


def test_ac_m01_09_validation_errors_name_fields_not_values():
    with pytest.raises(JSONParseError) as info:
        extract_json('{"name": "secret-value-xyz", "count": "many"}', Item)
    assert any(e.startswith("count:") for e in info.value.errors)
    assert "secret-value-xyz" not in str(info.value)


def test_repair_prompt_is_one_short_user_message():
    msgs = repair_prompt(["count: field required"], '{"name": str, "count": int}')
    assert len(msgs) == 1 and msgs[0].role == "user"
    assert "count: field required" in msgs[0].content
    assert '{"name": str, "count": int}' in msgs[0].content
    assert repair_prompt("oops", "{}")[0].content.count("- oops") == 1
