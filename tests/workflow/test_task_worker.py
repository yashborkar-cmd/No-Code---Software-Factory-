"""T05-07: the task worker with the static safety scan and task checks."""

from __future__ import annotations

from factory.orchestration.fakes import FakeSandbox, mock_deps
from factory.schemas.runs import RunStatus
from factory.storage.repos import EventLog
from tests.workflow.conftest import BUG_REQUEST, SAMPLE_REPO, edit, run_request, scripted_fixtures

ORIGINAL = "    return allowance - used"
UNSAFE = "    import os\n    os.system('echo clamp')\n    return max(allowance - used, 0)"
SAFE = "    return max(allowance - used, 0)"


def _history(deps, key: str, kind: str) -> list:
    return [e.data["to"] for e in EventLog(deps.conn).for_ticket(key) if e.kind == kind]


async def test_task_moves_through_tickets_and_ledger(deps):
    _run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                     key="LM")
    assert outcome.status == RunStatus.done
    (task,) = outcome.values["plan"].tasks
    assert _history(deps, task.ticket_key, "status_changed") == [
        "in_progress", "in_review", "resolved", "closed"]
    assert _history(deps, task.ticket_key, "ledger_changed") == [
        "ready", "running", "task_check", "merge_queue", "done"]
    comments = deps.tickets.repo.comments(task.ticket_key)
    assert any("never returns less than 0" in c.body for c in comments)   # handoff note
    task_calls = [c for c in deps.sandbox.calls if c.kind == "task"]
    assert [c.levels for c in task_calls] == [["compile", "import", "lint"]]
    assert task_calls[0].workspace.parts[-2:] == ("tasks", "T1")


async def test_changes_stay_in_the_task_workspace_until_merged(deps):
    seen = []

    def spy(call):
        if call.kind == "task":
            main = call.workspace.parents[1] / "main"
            seen.append(((main / "app" / "services.py").read_text(encoding="utf-8"),
                         (call.workspace / "app" / "services.py").read_text(encoding="utf-8")))
        return None

    deps.sandbox.rules.append(spy)
    await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO, key="LM")
    main_text, task_text = seen[0]
    assert ORIGINAL in main_text and "max(allowance - used, 0)" in task_text


async def test_blocking_safety_issue_triggers_a_fix(tmp_path):
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        ("py_os_system", edit("app/services.py", UNSAFE, SAFE, "removed the shell call")),
        ("TASK T1 [fix]", edit("app/services.py", ORIGINAL, UNSAFE, "clamped")),
    ]})
    deps = mock_deps(tmp_path / "run", fixtures_dir=fixtures, sandbox=FakeSandbox())
    try:
        run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                         key="LM")
        assert outcome.status == RunStatus.done
        prompts = [r.prompt_version.split("@")[0] for r in deps.gateway.requests]
        assert prompts == ["developer", "developer_fix"]
        fix_prompt = deps.gateway.requests[1].messages[-1].content
        assert "review:py_os_system:app/services.py" in fix_prompt
        (task,) = outcome.values["plan"].tasks
        assert deps.tickets.get(task.ticket_key).attempts == 1
        # the scan stopped the unsafe code before any task check ran
        task_checks = [c for c in deps.sandbox.calls if c.kind == "task"]
        assert len(task_checks) == 1
        merged = (deps.workspaces_root / run.project_id / "runs" / run.id / "main" / "app"
                  / "services.py").read_text(encoding="utf-8")
        assert "os.system" not in merged and SAFE.strip() in merged
    finally:
        deps.conn.close()
