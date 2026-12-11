"""T04-17: the repository mock fixtures drive the new-app, feature and bug-fix flows.

Each flow calls the agents in the order the orchestrator will (no orchestrator here),
applies their code changes to a workspace copy, and runs the generated tests with pytest.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from factory.agents.analyst import Analyst
from factory.agents.architect import Architect
from factory.agents.classifier import Classifier
from factory.agents.developer import Developer
from factory.agents.planner import Planner, endpoint_key
from factory.agents.qa import QAEngineer, criteria_in_names, generate_contract_tests
from factory.agents.reviewer import Reviewer
from factory.agents.spec_combined import CombinedSpecAgent
from factory.agents.types import (
    AnalystInput,
    ArchitectInput,
    ClassifierInput,
    CombinedSpecInput,
    DeveloperFixInput,
    DeveloperInput,
    PlannerInput,
    QACriteriaInput,
    ReviewerInput,
)
from factory.onboarding.index import build_index, locate
from factory.schemas.code import CodeChange, FileBlock
from factory.schemas.reports import TestFailure
from tests.unit.m04.conftest import REPO, make_ctx, make_profile

TEMPLATE = REPO / "templates" / "fastapi_sqlite"
SAMPLE = REPO / "fixtures" / "repos" / "python_fastapi"


def apply_change(workspace: Path, change: CodeChange) -> list[FileBlock]:
    """What the orchestrator does with a `CodeChange`; returns the changed files."""
    touched: dict[str, str] = {}
    for block in change.files:
        target = workspace / block.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(block.content, encoding="utf-8", newline="\n")
        touched[block.path] = block.content
    for edit in change.edits:
        target = workspace / edit.path
        content = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        assert content.count(edit.search) == 1, edit.path
        content = content.replace(edit.search, edit.replace, 1)
        target.write_text(content, encoding="utf-8", newline="\n")
        touched[edit.path] = content
    return [FileBlock(path=p, content=c) for p, c in touched.items()]


def run_pytest(workspace: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                          cwd=workspace, capture_output=True, text=True, timeout=300)


def copy(src: Path, tmp_path: Path) -> Path:
    target = tmp_path / "workspace"
    shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


async def test_new_app_flow(tmp_path):
    ctx, spy = make_ctx()
    request = "Build a to-do app where I can add, list and delete to-dos."
    task_profile = await Classifier().run(ClassifierInput(request=request, source_kind="new"),
                                          ctx)
    assert (task_profile.route, task_profile.classified_by) == ("new_app", "rules")
    requirements = await Analyst().run(AnalystInput(request=request,
                                                    complexity=task_profile.complexity), ctx)
    arch = await Architect().run(ArchitectInput(requirements=requirements, new_app=True), ctx)
    plan = await Planner().run(PlannerInput(task=task_profile, architecture=arch), ctx)
    assert [(t.id, t.kind) for t in plan.tasks] == [("T1", "migration"), ("T2", "backend"),
                                                    ("T3", "frontend")]
    workspace = copy(TEMPLATE, tmp_path)
    notes: dict[str, str] = {}
    changed: dict[str, list[FileBlock]] = {}
    for task in plan.tasks:
        change = await Developer().run(DeveloperInput(
            task=task, requirements=requirements, architecture=arch,
            workspace=str(workspace), file_layout=arch.file_layout,
            handoff_notes={d: notes[d] for d in task.depends_on}), ctx)
        changed[task.id] = apply_change(workspace, change)
        notes[task.id] = change.handoff_note
    t2_prompt = spy.requests[3].messages[1].content          # analyst, architect, T1, T2
    assert "TASK T2" in t2_prompt and "<<<DATA:handoff:T1>>>" in t2_prompt
    assert notes["T1"] in t2_prompt
    contract = generate_contract_tests(arch, None)
    criteria = await QAEngineer().run(QACriteriaInput(
        criteria=requirements.criteria, architecture=arch,
        existing_test_style=(workspace / "tests" / "test_health.py").read_text()), ctx)
    assert criteria_in_names(criteria.files) == {"AC-1", "AC-2", "AC-3"}
    apply_change(workspace, CodeChange(files=contract + criteria.files, edits=[],
                                       handoff_note=""))
    result = run_pytest(workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "15 passed" in result.stdout     # 4 template + 8 contract + 3 criteria
    assert spy.calls == 6                    # analyst, architect, 3 developer, qa

    index = build_index(workspace, "fp", backend="fallback")
    review = await Reviewer().run(ReviewerInput(
        changed_files=changed["T2"], task=plan.tasks[1], architecture=arch, index=index,
        baseline_routes=["GET /health"], previous_contents={
            "app/main.py": (TEMPLATE / "app" / "main.py").read_text()}), ctx)
    assert [i for i in review.issues if i.severity == "blocking"] == []
    assert spy.calls == 6


async def test_feature_flow(tmp_path):
    workspace = copy(SAMPLE, tmp_path)
    profile = make_profile(entry_points=["app/main.py"], file_count=12)
    ctx, spy = make_ctx(profile=profile)
    request = "Add an endpoint to export leave requests as CSV"
    task_profile = await Classifier().run(
        ClassifierInput(request=request, source_kind="local", profile=profile), ctx)
    assert (task_profile.route, task_profile.classified_by) == ("feature", "rules")
    base_routes = [f"{r.method} {r.path}" for r in build_index(workspace, "base",
                                                               backend="fallback").routes]
    spec = await CombinedSpecAgent().run(CombinedSpecInput(
        request=request, complexity=task_profile.complexity, routes=base_routes), ctx)
    plan = await Planner().run(PlannerInput(task=task_profile,
                                            architecture=spec.architecture), ctx)
    (task,) = plan.tasks
    assert task.interfaces == [endpoint_key(spec.architecture.endpoints[0])]
    change = await Developer().run(DeveloperInput(
        task=task, requirements=spec.requirements, architecture=spec.architecture,
        workspace=str(workspace), file_layout=spec.architecture.file_layout), ctx)
    changed = apply_change(workspace, change)
    criteria = await QAEngineer().run(QACriteriaInput(criteria=spec.requirements.criteria,
                                                      architecture=spec.architecture), ctx)
    tests = generate_contract_tests(spec.architecture, profile) + criteria.files
    apply_change(workspace, CodeChange(files=tests, edits=[], handoff_note=""))
    result = run_pytest(workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "5 passed" in result.stdout      # 2 existing + 2 contract + 1 criteria
    assert spy.calls == 3                    # combined spec, developer, qa

    review = await Reviewer().run(ReviewerInput(
        changed_files=changed, task=task, architecture=spec.architecture,
        index=build_index(workspace, "fp", backend="fallback"), baseline_routes=base_routes,
        previous_contents={"app/routers/leaves.py":
                           (SAMPLE / "app" / "routers" / "leaves.py").read_text()}), ctx)
    assert review.issues == []


REGRESSION = """from app.services import calculate_balance


def test_balance_never_negative():
    assert calculate_balance(20, 25) == 0
"""


async def test_bug_fix_flow(tmp_path):
    workspace = copy(SAMPLE, tmp_path)
    profile = make_profile(entry_points=["app/main.py"], file_count=12)
    ctx, spy = make_ctx(profile=profile)
    request = ("The leave balance goes negative when more days are used than the allowance;"
               " it should stop at zero. Fix it.")
    task_profile = await Classifier().run(
        ClassifierInput(request=request, source_kind="local", profile=profile), ctx)
    assert (task_profile.route, task_profile.classified_by) == ("bug_fix", "rules")
    refs = locate(build_index(workspace, "fp", backend="fallback"), request)
    assert "app/services.py" in {r.path for r in refs}
    plan = await Planner().run(PlannerInput(task=task_profile, bug_refs=refs,
                                            request=request), ctx)
    (task,) = plan.tasks
    change = await Developer().run(DeveloperInput(task=task, code_refs=refs,
                                                  workspace=str(workspace)), ctx)
    apply_change(workspace, change)
    (workspace / "tests" / "test_regression.py").write_text(REGRESSION, encoding="utf-8")
    result = run_pytest(workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert spy.calls == 1


@pytest.mark.parametrize("trace", ["", 'File "app/services.py", line 27, in calculate_balance'])
async def test_bug_fix_flow_in_fix_mode(tmp_path, trace):
    workspace = copy(SAMPLE, tmp_path)
    (workspace / "tests" / "test_regression.py").write_text(REGRESSION, encoding="utf-8")
    assert run_pytest(workspace).returncode == 1
    ctx, spy = make_ctx()
    refs = locate(build_index(workspace, "fp", backend="fallback"), "calculate_balance",
                  traceback=trace or None)
    from factory.schemas.plan import DevTask

    task = DevTask(id="T1", title="Fix balance", kind="fix", files=["app/services.py"],
                   interfaces=[], depends_on=[], criteria_ids=[], ticket_key=None)
    failure = TestFailure(test_id="tests/test_regression.py::test_balance_never_negative",
                          file="tests/test_regression.py", line=5,
                          message="assert -5 == 0", trace_tail=trace, fingerprint="b" * 40)
    change = await Developer().run(DeveloperFixInput(
        task=task, failures=[failure], snippets=refs[:2], workspace=str(workspace),
        previous_summary=""), ctx)
    apply_change(workspace, change)
    result = run_pytest(workspace)
    assert result.returncode == 0, result.stdout + result.stderr
    assert spy.calls == 1
