"""T05-20: the worker process: job claims, resume jobs, restart after a kill (AC-M05-13)."""

from __future__ import annotations

from factory.orchestration.alerts import AlertService
from factory.orchestration.fakes import FakeSandbox, mock_deps
from factory.orchestration.worker import Worker
from factory.schemas.runs import JobKind, RunStatus
from factory.storage.migrate import open_database
from tests.workflow.conftest import TODO_REQUEST, new_project, new_run
from tests.workflow.test_alert4 import _prompts


class Killed(BaseException):
    """Stands in for the worker process being killed mid-run."""


def kill_at_first_merge():
    seen = {"n": 0}

    def raise_on(call):
        if call.kind == "main" and "acceptance" in call.levels and "compile" in call.levels:
            seen["n"] += 1
            if seen["n"] == 1:
                return Killed()
        return None
    return raise_on


async def test_worker_runs_onboard_and_run_epic_jobs(deps):
    project = new_project(deps, key="WK")
    deps.jobs.enqueue(JobKind.onboard, {"project_id": project.id})
    async with Worker(deps, "w1") as worker:
        await worker.run_until_idle()
    assert deps.projects.get_profile(project.id) is not None
    run = new_run(deps, TODO_REQUEST)
    job = deps.jobs.enqueue(JobKind.run_epic, {"run_id": run.id})
    async with Worker(deps, "w1") as worker:
        await worker.run_until_idle()
    assert deps.runs.get(run.id).status == RunStatus.done
    assert deps.jobs.get(job.id).status == "done"


async def test_resume_jobs_continue_a_waiting_run(tmp_path):
    deps = mock_deps(tmp_path, faults=["ok", "fatal"])
    try:
        run = new_run(deps, TODO_REQUEST)
        deps.jobs.enqueue(JobKind.run_epic, {"run_id": run.id})
        async with Worker(deps, "w1") as worker:
            await worker.run_until_idle()
        assert deps.runs.get(run.id).status == RunStatus.waiting_human
        (alert,) = deps.alerts.list(run.id)
        AlertService(deps).answer(alert.id, "retry")            # the web app's answer
        async with Worker(deps, "w1") as worker:
            await worker.run_until_idle()
        assert deps.runs.get(run.id).status == RunStatus.done
        assert all(j.status == "done" for j in deps.jobs.list())
    finally:
        deps.conn.close()


async def test_provider_check_answers_alert_4_with_retry(tmp_path):
    async def provider_ok() -> bool:
        return True

    deps = mock_deps(tmp_path, faults=["ok", "fatal"])
    try:
        run = new_run(deps, TODO_REQUEST)
        deps.jobs.enqueue(JobKind.run_epic, {"run_id": run.id})
        async with Worker(deps, "w1") as worker:
            await worker.run_until_idle()
        deps.provider_check = provider_ok
        async with Worker(deps, "w1") as worker:
            await worker.run_until_idle()
        assert deps.runs.get(run.id).status == RunStatus.done
        assert deps.alerts.list(run.id)[0].answer == "retry"
    finally:
        deps.conn.close()


async def test_ac_m05_13_killed_worker_resumes_after_restart(tmp_path):
    deps = mock_deps(tmp_path, sandbox=FakeSandbox(raise_on=kill_at_first_merge()))
    run = new_run(deps, TODO_REQUEST)
    job = deps.jobs.enqueue(JobKind.run_epic, {"run_id": run.id})
    async with Worker(deps, "w1") as worker:
        await worker.run_until_idle()        # the job's task dies mid-run with `Killed`
    # what a killed process leaves behind: the run and its job are still `running`
    assert deps.runs.get(run.id).status == RunStatus.running
    assert deps.jobs.get(job.id).status == "running"
    before = _prompts(deps)
    assert before.count("analyst") == 1 and before.count("developer") == 2
    deps.conn.close()

    # a new process: new connection, new gateway, same database and checkpoints
    conn = open_database(tmp_path / "data" / "factory.db")
    deps2 = mock_deps(tmp_path, conn=conn, sandbox=FakeSandbox())
    try:
        async with Worker(deps2, "w2") as worker:
            assert await worker.startup() == [run.id]
            await worker.run_until_idle()
        assert deps2.runs.get(run.id).status == RunStatus.done
        after = _prompts(deps2)
        assert "analyst" not in after and "architect" not in after   # finished nodes kept
        assert after.count("developer") == 1                         # only T2 was left
        assert deps2.deliveries.get(run.id).pass_rate == 1.0
        # the budget continued from what the first process had spent
        assert deps2.gateway.budget.snapshot(run.id)["calls"] == len(before) + len(after)
    finally:
        conn.close()
