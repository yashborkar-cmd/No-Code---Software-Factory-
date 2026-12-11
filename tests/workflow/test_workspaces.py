"""T05-04: run and task copies, patch sets, three-way merge, snapshots."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.agents.types import OutputRejected
from factory.core.errors import PathViolation
from factory.orchestration.workspaces import RunWorkspace, merge3, read_file, write_file
from factory.schemas.code import CodeChange, EditBlock, FileBlock

APP = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"


@pytest.fixture
def ws(tmp_path: Path) -> RunWorkspace:
    base = tmp_path / "p1" / "base"
    write_file(base, "app/calc.py", APP)
    write_file(base, "README.md", "readme\n")
    (base / "node_modules" / "x").mkdir(parents=True)
    workspace = RunWorkspace(tmp_path, "p1", "run1")
    workspace.ensure_main()
    return workspace


def _change(files=(), edits=()) -> CodeChange:
    return CodeChange(files=[FileBlock(path=p, content=c) for p, c in files],
                      edits=[EditBlock(path=p, search=s, replace=r) for p, s, r in edits],
                      handoff_note="")


def test_run_and_task_copies(ws):
    assert ws.main == ws.run_dir / "main" and read_file(ws.main, "app/calc.py") == APP
    assert not (ws.main / "node_modules").exists()      # heavy folders are skipped
    task = ws.start_task("T1")
    assert task == ws.run_dir / "tasks" / "T1" and read_file(task, "README.md") == "readme\n"
    ws.apply_change("T1", _change(files=[("app/new.py", "x = 1\n")]))
    assert read_file(ws.main, "app/new.py") is None      # main is untouched


def test_changes_apply_only_inside_the_task_workspace(ws):
    ws.start_task("T1")
    with pytest.raises(PathViolation):
        ws.apply_change("T1", CodeChange.model_construct(
            files=[FileBlock.model_construct(path="../../escape.py", content="x")],
            edits=[], handoff_note=""))


def test_patch_set_records_before_and_after(ws):
    ws.start_task("T1")
    changed = ws.apply_change("T1", _change(
        files=[("app/models.py", "M = 1\n")],
        edits=[("app/calc.py", "return a + b", "return a + b  # sum")]))
    assert changed == ["app/calc.py", "app/models.py"]
    patch = ws.load_patch("T1")
    assert patch.files["app/models.py"].before is None
    assert patch.files["app/calc.py"].before == APP
    ws.apply_change("T1", _change(edits=[("app/calc.py", "# sum", "# total")]))
    patch = ws.load_patch("T1")
    assert patch.files["app/calc.py"].before == APP           # first pre-image kept
    assert "# total" in patch.files["app/calc.py"].after


def test_edit_not_found_once_is_rejected(ws):
    ws.start_task("T1")
    with pytest.raises(OutputRejected):
        ws.apply_change("T1", _change(edits=[("app/calc.py", "missing text", "x")]))
    with pytest.raises(OutputRejected):
        ws.apply_change("T1", _change(edits=[("app/calc.py", "(a, b)", "(x, y)")]))


def test_merge_three_way():
    base = "a\nb\nc\nd\ne\n"
    assert merge3(base, "A\nb\nc\nd\ne\n", "a\nb\nc\nd\nE\n") == "A\nb\nc\nd\nE\n"
    assert merge3(base, "A\nb\nc\nd\ne\n", "X\nb\nc\nd\ne\n") is None    # same line
    assert merge3(base, base, "new\n") == "new\n"
    assert merge3(None, None, "new\n") == "new\n"
    assert merge3(None, "other\n", "new\n") is None


def test_apply_patch_merges_and_detects_conflicts(ws):
    ws.start_task("T1")
    ws.start_task("T2")
    ws.apply_change("T1", _change(edits=[("app/calc.py", "return a + b", "return b + a")]))
    ws.apply_change("T2", _change(edits=[("app/calc.py", "return a - b", "return -(b - a)")]))
    ws.start_task("T3")
    ws.apply_change("T3", _change(edits=[("app/calc.py", "return a + b", "return sum((a, b))")]))
    first = ws.apply_patch(ws.load_patch("T1"))
    assert first.ok and first.applied == ["app/calc.py"] and first.preimage == {
        "app/calc.py": APP}
    second = ws.apply_patch(ws.load_patch("T2"))            # other lines: merged
    assert second.ok
    assert "return b + a" in read_file(ws.main, "app/calc.py")
    assert "return -(b - a)" in read_file(ws.main, "app/calc.py")
    third = ws.apply_patch(ws.load_patch("T3"))             # same line: conflict
    assert third.conflicts == ["app/calc.py"] and not third.applied
    assert "sum((a, b))" not in read_file(ws.main, "app/calc.py")


def test_snapshots_undo_to_last_green(ws):
    for tid, text in (("T1", "one"), ("T2", "two"), ("T3", "three")):
        ws.start_task(tid)
        ws.apply_change(tid, _change(files=[(f"app/{tid}.py", text)]))
    result = ws.apply_patch(ws.load_patch("T1"))
    ws.record_merge("T1", result.preimage)
    assert ws.mark_green() == 1
    for tid in ("T2", "T3"):
        ws.record_merge(tid, ws.apply_patch(ws.load_patch(tid)).preimage)
    assert ws.merged_since_green() == ["T2", "T3"]
    assert ws.undo_to(1) == ["T2", "T3"]
    assert read_file(ws.main, "app/T1.py") == "one"
    assert read_file(ws.main, "app/T2.py") is None and read_file(ws.main, "app/T3.py") is None
    assert ws.merged_since_green() == [] and not (ws.snapshots / "2").exists()


def test_start_task_can_carry_its_patch_onto_new_main(ws):
    ws.start_task("T1")
    ws.apply_change("T1", _change(files=[("app/t1.py", "v1\n")]))
    write_file(ws.main, "README.md", "changed meanwhile\n")
    task = ws.start_task("T1", carry_patch=True)
    assert read_file(task, "app/t1.py") == "v1\n"
    assert read_file(task, "README.md") == "changed meanwhile\n"
    assert ws.load_patch("T1").files["app/t1.py"].before is None
    assert ws.start_task("T1") and ws.load_patch("T1").files == {}


def test_changed_files_and_quarantine(ws):
    write_file(ws.main, "app/calc.py", APP + "\n# more\n")
    write_file(ws.main, "app/new.py", "n\n")
    (ws.main / "README.md").unlink()
    assert ws.changed_files() == {"README.md": None, "app/calc.py": APP + "\n# more\n",
                                  "app/new.py": "n\n"}
    ws.start_task("T9")
    target = ws.quarantine("T9")
    assert target is not None and target.is_dir() and not ws.task_dir("T9").exists()


def test_state_files(ws):
    ws.save_state("failures-T1", [{"test_id": "x"}])
    assert ws.load_state("failures-T1") == [{"test_id": "x"}]
    assert ws.load_state("missing", {}) == {}
