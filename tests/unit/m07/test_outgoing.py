"""T07-04a: the outgoing secret check looks only at lines the factory added."""

from __future__ import annotations

from factory.delivery.outgoing import check_changes, factory_changes
from factory.orchestration.workspaces import RunWorkspace

from .conftest import FAKE_KEY, OLD_KEY, write


def workspace(tmp_path) -> RunWorkspace:
    ws = RunWorkspace(tmp_path / "work", "p1", "r1")
    write(ws.base, "app/old.py", f'TOKEN = "{OLD_KEY}"\nprint(1)\n')
    write(ws.base, "app/keep.py", "x = 1\n")
    write(ws.main, "app/old.py", f'TOKEN = "{OLD_KEY}"\nprint(1)\nprint(2)\n')
    write(ws.main, "app/keep.py", "x = 1\n")
    return ws


def test_changes_cover_added_modified_and_deleted(tmp_path):
    ws = workspace(tmp_path)
    write(ws.main, "app/new.py", "y = 2\n")
    (ws.main / "app/keep.py").unlink()
    write(ws.main, ".env", "A=1\n")
    write(ws.main, ".env.example", "A=\n")
    changes = factory_changes(ws)
    assert set(changes) == {"app/old.py", "app/new.py", "app/keep.py", ".env.example"}
    assert changes["app/keep.py"] is None


def test_existing_secret_is_not_introduced(tmp_path, policy):
    ws = workspace(tmp_path)
    result = check_changes(factory_changes(ws), ws.base, policy.redaction)
    assert result.introduced == [] and not result.blocked


def test_new_hardcoded_key_is_introduced_and_sanitised(tmp_path, policy):
    ws = workspace(tmp_path)
    write(ws.main, "app/old.py",
          f'TOKEN = "{OLD_KEY}"\nprint(1)\nAPI_KEY = "{FAKE_KEY}"\n')
    result = check_changes(factory_changes(ws), ws.base, policy.redaction)
    assert result.blocked
    finding = result.introduced[0]
    assert finding.path == "app/old.py" and finding.line == 3
    clean = result.sanitized["app/old.py"]
    assert FAKE_KEY not in clean and "[REDACTED:" in clean
    assert OLD_KEY in clean                 # secrets already in the repository stay as they are
    assert FAKE_KEY not in repr(result) and FAKE_KEY not in finding.model_dump_json()


def test_new_file_with_key_is_introduced(tmp_path, policy):
    ws = workspace(tmp_path)
    write(ws.main, "app/cfg.py", f'API_KEY = "{FAKE_KEY}"\n')
    result = check_changes(factory_changes(ws), ws.base, policy.redaction)
    assert [f.path for f in result.introduced] == ["app/cfg.py"]
