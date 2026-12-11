"""T05-14: agent-owned failure handling (no human alert): sandbox violation, unsafe,
unverified, analysis-only. Unsafe is in `test_review.py`, analysis-only in
`test_graph.py`; budget stops in `test_budget.py`."""

from __future__ import annotations

from factory.core.errors import SandboxViolation
from factory.orchestration.fakes import FakeSandbox, mock_deps
from factory.schemas.project import ProjectMode
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker
from tests.workflow.conftest import BUG_REQUEST, SAMPLE_REPO, TODO_REQUEST, run_request


def violations(times: int):
    calls = {"n": 0}

    def raise_on(call):
        if call.kind != "task" or calls["n"] >= times:
            return None
        calls["n"] += 1
        return SandboxViolation("memory limit exceeded")
    return raise_on


async def test_sandbox_violation_quarantines_and_regenerates_once(tmp_path):
    deps = mock_deps(tmp_path, sandbox=FakeSandbox(raise_on=violations(1)))
    try:
        run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                         key="LM")
        assert outcome.status == RunStatus.done
        quarantine = deps.workspaces_root / run.project_id / "runs" / run.id / "quarantine"
        assert (quarantine / "T1" / "app" / "services.py").is_file()
        builds = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer@")]
        assert len(builds) == 2                                  # regenerated once
        assert "stopped by the sandbox (memory limit exceeded)" in \
            builds[1].messages[-1].content
    finally:
        deps.conn.close()


async def test_second_sandbox_violation_parks_the_task(tmp_path):
    deps = mock_deps(tmp_path, sandbox=FakeSandbox(raise_on=violations(2)))
    try:
        _run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                          key="LM")
        (task,) = outcome.values["plan"].tasks
        ticket = deps.tickets.get(task.ticket_key)
        assert ticket.ledger_state == "parked" and TicketMarker.parked in ticket.markers
        assert "sandbox violation twice" in deps.tickets.repo.comments(ticket.key)[-1].body
        assert outcome.status == RunStatus.failed
    finally:
        deps.conn.close()


async def test_unverified_project_skips_test_levels_and_is_labelled(tmp_path):
    deps = mock_deps(tmp_path)
    from factory.onboarding.service import onboard

    def onboard_unverified(project):
        profile = onboard(project, conn=deps.conn, sandbox=deps.sandbox, policy=deps.policy,
                          workspaces_root=deps.workspaces_root)
        profile = profile.model_copy(update={"mode": ProjectMode.unverified,
                                             "test_command": None, "baseline": None})
        return deps.projects.save_profile(profile)

    deps.onboard = onboard_unverified
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done
        levels = {tuple(c.levels) for c in deps.sandbox.calls[1:]}   # after the baseline
        assert levels <= {("compile", "import", "lint")}
        assert "unverified" in outcome.values["labels"]
        assert "unverified" in deps.deliveries.get(run.id).labels
        assert TicketMarker.unverified in deps.tickets.get(run.epic_key).markers
        assert deps.deliveries.get(run.id).pass_rate is None        # no tests ran
        assert "needs_review" not in outcome.values["labels"]
        assert deps.alerts.list(run.id) == []
    finally:
        deps.conn.close()
