"""T01-03: file and edit block parsers with path checks (AC-M01-10)."""

import pytest

from factory.core.errors import ParseError
from factory.llm.parsing import parse_edit_blocks, parse_file_blocks

FILES = """Plan: two files.
### FILE: app/main.py
from fastapi import FastAPI
app = FastAPI()
### END
### FILE: tests/test_main.py
```python
def test_ok():
    assert True
```
### END
done"""

EDITS = """### EDIT: app/main.py
<<<<<<< SEARCH
x = 1
=======
x = 2
>>>>>>> REPLACE
<<<<<<< SEARCH
y = 1
=======
>>>>>>> REPLACE
### END"""


def test_parse_file_blocks():
    blocks = parse_file_blocks(FILES)
    assert [b.path for b in blocks] == ["app/main.py", "tests/test_main.py"]
    assert blocks[0].content == "from fastapi import FastAPI\napp = FastAPI()\n"
    assert blocks[1].content == "def test_ok():\n    assert True\n"


def test_parse_file_blocks_crlf_and_none():
    assert parse_file_blocks(FILES.replace("\n", "\r\n"))[0].content.endswith("FastAPI()\n")
    assert parse_file_blocks("no blocks here") == []


def test_parse_edit_blocks_multiple_pairs():
    edits = parse_edit_blocks(EDITS)
    assert [(e.path, e.search, e.replace) for e in edits] == [
        ("app/main.py", "x = 1\n", "x = 2\n"), ("app/main.py", "y = 1\n", "")]


@pytest.mark.parametrize("path", ["/etc/passwd", "../outside.py", "app/../../x.py",
                                  "C:\\Windows\\x.py", "C:/x.py", "\\\\server\\share\\x"])
def test_ac_m01_10_file_blocks_reject_unsafe_paths(path):
    with pytest.raises(ParseError):
        parse_file_blocks(f"### FILE: {path}\nx\n### END")


@pytest.mark.parametrize("path", ["/etc/passwd", "../outside.py", "a/../../b.py"])
def test_ac_m01_10_edit_blocks_reject_unsafe_paths(path):
    with pytest.raises(ParseError):
        parse_edit_blocks(f"### EDIT: {path}\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n"
                          "### END")


def test_backslash_paths_are_normalised():
    assert parse_file_blocks("### FILE: app\\x.py\nx\n### END")[0].path == "app/x.py"


@pytest.mark.parametrize("text", [
    "### FILE: a.py\nx\n",
    "### FILE: a.py\nx\n### FILE: b.py\ny\n### END",
])
def test_unterminated_file_block_raises(text):
    with pytest.raises(ParseError):
        parse_file_blocks(text)


@pytest.mark.parametrize("text", [
    "### EDIT: a.py\n<<<<<<< SEARCH\na\n=======\nb\n### END",
    "### EDIT: a.py\nrandom\n### END",
    "### EDIT: a.py\n### END",
    "### EDIT: a.py\n<<<<<<< SEARCH\n=======\nb\n>>>>>>> REPLACE\n### END",
    "### EDIT: a.py\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n",
])
def test_malformed_edit_blocks_raise(text):
    with pytest.raises(ParseError):
        parse_edit_blocks(text)
