"""T04-16: prompt token sizes per agent on the sample tasks (AC-M04-12).

The sizes are kept in `snapshots/prompt_sizes.json` so prompt growth shows up in review.
After an intended prompt change, refresh it with:
    FACTORY_UPDATE_SNAPSHOTS=1 pytest tests/unit/m04/test_prompt_sizes.py
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from factory.agents.analyst import Analyst
from factory.agents.architect import Architect
from factory.agents.classifier import Classifier
from factory.agents.developer import Developer
from factory.agents.planner import Planner
from factory.agents.qa import QAEngineer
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
from factory.llm.tokens import estimate
from factory.onboarding.index import CodeRef
from factory.schemas.code import FileBlock
from factory.schemas.plan import DevTask
from factory.schemas.reports import TestFailure
from factory.schemas.specs import ArchitectureSpec, ModuleSpec, TaskProfile
from tests.unit.m04.conftest import REPO, ScriptedGateway, make_policy, make_profile, scripted_ctx
from tests.unit.m04.samples import todo_architecture, todo_requirements

SNAPSHOT = Path(__file__).parent / "snapshots" / "prompt_sizes.json"
REQ_JSON = "```json\n" + todo_requirements().model_dump_json() + "\n```"
ARCH_JSON = "```json\n" + todo_architecture().model_dump_json() + "\n```"
COMBINED_JSON = ('```json\n{"requirements": ' + todo_requirements().model_dump_json()
                 + ', "architecture": ' + todo_architecture().model_dump_json() + "}\n```")
TESTS = "### FILE: tests/test_criteria.py\ndef test_ac_1_x():\n    pass\n\n\n" \
        "def test_ac_2_x():\n    pass\n\n\ndef test_ac_3_x():\n    pass\n### END\n"


def complex_profile() -> TaskProfile:
    table = make_policy().routes["feature"]
    return TaskProfile(task_type="feature", complexity="complex", route="feature",
                       needs_requirements=True, needs_architecture=True, agents=table.agents,
                       parallel_groups=[], validation=table.validation,
                       classified_by="rules", confidence=1.0, reasons=[])


def seven_modules() -> ArchitectureSpec:
    modules = [ModuleSpec(name=f"mod{i}", files=[f"app/mod{i}.py"],
                          depends_on=[f"mod{(i % 7) + 1}"]) for i in range(1, 8)]
    return ArchitectureSpec(stack="FastAPI", modules=modules, tables=[], endpoints=[],
                            file_layout=[], security_notes=[])


async def measure(tmp_path: Path) -> dict[str, dict[str, int]]:
    template = tmp_path / "template"
    shutil.copytree(REPO / "templates" / "fastapi_sqlite", template)
    sample = tmp_path / "sample"
    shutil.copytree(REPO / "fixtures" / "repos" / "python_fastapi", sample)
    task = DevTask(id="T2", title="Module todos", kind="backend",
                   files=["app/routers/todos.py", "app/main.py"],
                   interfaces=["GET /todos", "POST /todos"], depends_on=["T1"],
                   criteria_ids=["AC-1", "AC-2"], ticket_key=None)
    fix_task = DevTask(id="T1", title="Fix balance", kind="fix", files=["app/services.py"],
                       interfaces=[], depends_on=[], criteria_ids=[], ticket_key=None)
    failure = TestFailure(test_id="tests/test_leaves.py::test_balance", file="tests/test_leaves.py",
                          line=9, message="assert -2 == 0", trace_tail="line\n" * 20,
                          fingerprint="f" * 40)
    profile = make_profile(outline="python fastapi leave tracker; routes GET /leaves, "
                           "POST /leaves; tests in tests/")
    cases = [
        ("classifier", Classifier(), ClassifierInput(
            request="Add CSV export to the report page; it currently fails with an error",
            source_kind="local", profile=profile),
         '{"task_type": "feature", "complexity": "medium"}'),
        ("analyst", Analyst(), AnalystInput(request="Build a to-do app with due dates"),
         REQ_JSON),
        ("architect", Architect(), ArchitectInput(requirements=todo_requirements(),
                                                  new_app=True), ARCH_JSON),
        ("spec_combined", CombinedSpecAgent(), CombinedSpecInput(
            request="Add CSV export of leave requests", profile=profile,
            routes=["GET /leaves", "POST /leaves"]), COMBINED_JSON),
        ("planner", Planner(), PlannerInput(task=complex_profile(),
                                            architecture=seven_modules()),
         '{"edges": [["T2", "T3"]]}'),
        ("developer", Developer(), DeveloperInput(
            task=task, requirements=todo_requirements(), architecture=todo_architecture(),
            workspace=str(template), file_layout=todo_architecture().file_layout,
            handoff_notes={"T1": "todos table in app/db.py SCHEMA"}),
         "### FILE: app/routers/todos.py\nx = 1\n### END\n"),
        ("developer_fix", Developer(), DeveloperFixInput(
            task=fix_task, failures=[failure], workspace=str(sample),
            snippets=[CodeRef(path="app/services.py", symbol="calculate_balance", start=25,
                              end=27, root=str(sample))],
            criteria=[todo_requirements().criteria[0]], previous_summary="none"),
         "### EDIT: app/services.py\n<<<<<<< SEARCH\n    return allowance - used\n=======\n"
         "    return max(allowance - used, 0)\n>>>>>>> REPLACE\n### END\n"),
        ("qa", QAEngineer(), QACriteriaInput(criteria=todo_requirements().criteria,
                                             architecture=todo_architecture()), TESTS),
        ("reviewer", Reviewer(), ReviewerInput(
            changed_files=[FileBlock(path="app/routers/todos.py",
                                     content="router = APIRouter()\n" * 20)],
            architecture=todo_architecture(), complexity="complex",
            llm_review_allowed=True), '{"issues": []}'),
    ]
    sizes = {}
    for name, agent, data, reply in cases:
        gateway = ScriptedGateway(reply)
        await agent.run(data, scripted_ctx(gateway, profile=None))
        system, user = gateway.requests[0].messages
        sizes[name] = {"system": estimate(system.content), "user": estimate(user.content)}
    return sizes


async def test_ac_m04_12_prompt_sizes_match_the_snapshot(tmp_path):
    sizes = await measure(tmp_path)
    for name, size in sizes.items():
        assert size["system"] < 400, f"{name} system prompt is {size['system']} tokens"
    if os.environ.get("FACTORY_UPDATE_SNAPSHOTS") == "1":
        SNAPSHOT.write_text(json.dumps(sizes, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8", newline="\n")
    assert SNAPSHOT.exists(), "no prompt size snapshot; create it with FACTORY_UPDATE_SNAPSHOTS=1"
    recorded = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sizes == recorded, (
        "prompt sizes changed; if intended, run FACTORY_UPDATE_SNAPSHOTS=1 pytest "
        f"{Path(__file__).name} and commit the snapshot.\nnow: {sizes}\nwas: {recorded}")
