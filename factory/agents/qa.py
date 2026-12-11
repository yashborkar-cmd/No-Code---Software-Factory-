"""QA Engineer.

- `generate_contract_tests(arch, profile)`: deterministic, no LLM. For Python/FastAPI
  projects a pytest file with one test per endpoint and status code (other languages get
  contract coverage from M02's HTTP smoke runner at preview time).
- `write_criteria_tests(...)` (also `run`): one LLM call writing tests in the project's
  own framework; every test name carries its `AC-n` id.
- `report(test_report, plan)`: deterministic; one bug draft per failure fingerprint, with
  the linked criteria and the suspected task (by file ownership).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from factory.agents.base import BaseAgent, CodeOutput, parse_code
from factory.agents.context import as_data, detect_test_framework, language_brief, spec_digest
from factory.agents.types import BugDraft, OutputRejected, QACriteriaInput
from factory.core.errors import ParseError
from factory.core.interfaces import AgentContext
from factory.core.redaction import redact
from factory.schemas.code import CodeChange, FileBlock
from factory.schemas.common import AgentName
from factory.schemas.plan import ImplementationPlan
from factory.schemas.project import LanguageId, ProjectProfile
from factory.schemas.reports import TestFailure, TestReport
from factory.schemas.specs import AcceptanceCriterion, ArchitectureSpec, Endpoint

TEMPLATES = Path(__file__).resolve().parent / "templates"
CONTRACT_FILE = "tests/test_contract.py"
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
_PARAM_RE = re.compile(r"\{([^}/]+)\}")
_AC_RE = re.compile(r"\bAC[-_ ]?(\d+)", re.IGNORECASE)
_AC_IN_NAME_RE = re.compile(r"(?:^|[^A-Za-z0-9])AC[-_]?(\d+)(?![0-9])", re.IGNORECASE)
TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec|specs)/|(?:^|/)test_[^/]+\.py$|_test\.py$|"
    r"\.(?:test|spec)\.[cm]?[jt]sx?$|Tests?\.(?:java|cs)$", re.IGNORECASE)


# ---- contract tests (deterministic) -------------------------------------------------

@lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(loader=FileSystemLoader(str(TEMPLATES)), undefined=StrictUndefined,
                       keep_trailing_newline=True, autoescape=False)


def _sample(schema: dict | None, depth: int = 0):
    """A deterministic valid value for a small JSON schema."""
    if not isinstance(schema, dict) or depth > 4:
        return "sample"
    if schema.get("enum"):
        return schema["enum"][0]
    kind = schema.get("type")
    fmt = schema.get("format")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties") or {}
        return {str(k): _sample(v, depth + 1) for k, v in props.items()}
    if kind == "array":
        return []
    if kind == "integer":
        return 1
    if kind == "number":
        return 1.0
    if kind == "boolean":
        return True
    return {"date": "2026-01-01", "date-time": "2026-01-01T00:00:00",
            "email": "user@example.com"}.get(fmt, "sample")


def _required(schema: dict | None) -> bool:
    return isinstance(schema, dict) and bool(schema.get("required"))


def _url_expr(path: str, value: str) -> str:
    """A Python expression for `path` with every `{param}` replaced by `value` (an
    expression); literal parts are JSON-quoted, so nothing from the contract is code."""
    pieces: list[str] = []
    last = 0
    for m in _PARAM_RE.finditer(path):
        if m.start() > last:
            pieces.append(json.dumps(path[last:m.start()]))
        pieces.append(f"str({value})")
        last = m.end()
    if last < len(path):
        pieces.append(json.dumps(path[last:]))
    return " + ".join(pieces) or json.dumps("/")


def _slug(path: str) -> str:
    parts = []
    for segment in path.strip("/").split("/"):
        m = _PARAM_RE.fullmatch(segment)
        parts.append(f"by_{m.group(1)}" if m else segment)
    return re.sub(r"[^a-z0-9]+", "_", "_".join(parts).lower()).strip("_") or "root"


def _creator(endpoint: Endpoint, endpoints: list[Endpoint]) -> Endpoint | None:
    """The POST on the collection path, used to create a record for `/x/{id}` tests."""
    collection = _PARAM_RE.sub("", endpoint.path).rstrip("/")
    collection = re.sub(r"/+$", "", re.sub(r"//+", "/", collection))
    for other in endpoints:
        if other.method.upper() == "POST" and other.path.rstrip("/") == collection and \
                not _PARAM_RE.search(other.path) and any(200 <= c < 300
                                                         for c in other.status_codes):
            return other
    return None


def _test_case(endpoint: Endpoint, code: int, endpoints: list[Endpoint], name: str) -> dict:
    method = endpoint.method.upper()
    has_params = bool(_PARAM_RE.search(endpoint.path))
    sends_body = method in {"POST", "PUT", "PATCH"} and endpoint.request_schema is not None
    body = repr(_sample(endpoint.request_schema)) if sends_body else None
    case = {"name": name, "method": method, "code": code, "creator": None, "skip": None,
            "url": _url_expr(endpoint.path, "MISSING_ID"), "body": body}
    if code == 404 and has_params:
        return case
    if code == 422 and sends_body and _required(endpoint.request_schema):
        return {**case, "body": "{}"}
    if 200 <= code < 300:
        if not has_params:
            return case
        creator = _creator(endpoint, endpoints)
        if creator is not None:
            return {**case, "url": _url_expr(endpoint.path, "ident"),
                    "creator": {"path": creator.path,
                                "body": repr(_sample(creator.request_schema))}}
    return {**case, "skip": f"no deterministic request gives {code} for {method} "
                            f"{endpoint.path}"}


def _app_target(profile: ProjectProfile | None) -> tuple[str, str]:
    """(module, attribute) of the ASGI app, from the profile's entry points."""
    entries = profile.entry_points if profile else []
    entry = next((e for e in entries if e.endswith(".py") and "main" in e), None) or next(
        (e for e in entries if e.endswith(".py")), "app/main.py")
    module = entry[:-3].replace("\\", "/").strip("/").replace("/", ".")
    if not re.fullmatch(r"[A-Za-z_][\w.]*", module):
        module = "app.main"
    return module, "app"


def is_fastapi(profile: ProjectProfile | None) -> bool:
    if profile is None:
        return True       # new apps use the FastAPI template
    return profile.language == LanguageId.python and (profile.framework or "").lower() == \
        "fastapi"


def generate_contract_tests(arch: ArchitectureSpec,
                            profile: ProjectProfile | None) -> list[FileBlock]:
    """One pytest file for FastAPI projects; empty for other stacks."""
    if not is_fastapi(profile):
        return []
    endpoints = [e for e in arch.endpoints if e.method.upper() in METHODS]
    if not endpoints:
        return []
    names: set[str] = set()
    tests = []
    for endpoint in endpoints:
        criteria = "".join(f"_ac_{n}" for c in endpoint.criteria_ids
                           for n in _AC_RE.findall(c))
        for code in sorted(set(endpoint.status_codes)):
            base = f"test_contract_{endpoint.method.lower()}_{_slug(endpoint.path)}_{code}"
            name = base + criteria
            suffix = 2
            while name in names:
                name = f"{base}_{suffix}{criteria}"
                suffix += 1
            names.add(name)
            tests.append(_test_case(endpoint, code, endpoints, name))
    module, attr = _app_target(profile)
    listed = [{"method": e.method.lower(), "norm_path": _PARAM_RE.sub("{}", e.path),
               "label": f"{e.method.upper()} {e.path} is not registered"} for e in endpoints]
    id_keys = sorted({m.group(1) for e in endpoints for m in _PARAM_RE.finditer(e.path)})
    content = _env().get_template("contract_fastapi.py.j2").render(
        module=module, attr=attr, endpoints=listed, tests=tests,
        id_keys=repr(["id", *[k for k in id_keys if k != "id"]]))
    return [FileBlock(path=CONTRACT_FILE, content=content.replace("\r\n", "\n"))]


# ---- criteria tests (LLM) -----------------------------------------------------------

_NAMING = {
    "pytest": ("tests", "test functions named test_ac_<n>_<what>, e.g. test_ac_1_creates_todo"),
    "jest": ("test", 'test("AC-1: <what>", ...)'),
    "vitest": ("test", 'test("AC-1: <what>", ...)'),
    "mocha": ("test", 'it("AC-1: <what>", ...)'),
    "node:test": ("test", 'test("AC-1: <what>", ...)'),
    "junit": ("src/test/java", "methods named ac_1_<what>"),
    "xunit": ("Tests", "methods named AC_1_<what>"),
}
_TEST_NAME_RES = [
    re.compile(r"\bdef\s+(test\w*)"),                                     # pytest
    re.compile(r"\b(?:it|test)\s*\(\s*(['\"`])(.+?)\1"),                  # JS frameworks
    re.compile(r"\b(?:public\s+)?(?:async\s+)?(?:void|Task)\s+(\w+)\s*\("),  # JUnit, xUnit
]


def extract_test_names(content: str) -> list[str]:
    names: list[str] = []
    for regex in _TEST_NAME_RES:
        for m in regex.finditer(content):
            names.append(m.group(m.lastindex or 1))
    return names


def criteria_in_names(files: list[FileBlock]) -> set[str]:
    found: set[str] = set()
    for block in files:
        for name in extract_test_names(block.content):
            found |= {f"AC-{int(n)}" for n in _AC_IN_NAME_RE.findall(name)}
    return found


def _criteria_text(criteria: list[AcceptanceCriterion]) -> str:
    return "\n".join(f"{c.id}: Given {c.given}; when {c.when}; then {c.then}"
                     for c in criteria)


# ---- bug drafts (deterministic) -----------------------------------------------------

def _norm(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _owner(failures: list[TestFailure], plan: ImplementationPlan | None,
           criteria: list[str]) -> str | None:
    if plan is None:
        return None
    candidates = [_norm(f.file) for f in failures if f.file]
    for f in failures:
        candidates += [_norm(m) for m in re.findall(r"[\w./\\-]+\.\w+", f.trace_tail)]
    for candidate in candidates:
        for task in plan.tasks:
            if any(candidate == _norm(p) or candidate.endswith("/" + _norm(p))
                   for p in task.files):
                return task.id
    for task in plan.tasks:
        if criteria and set(criteria) & set(task.criteria_ids):
            return task.id
    return None


# ---- the agent ----------------------------------------------------------------------

class QAEngineer(BaseAgent):
    name = AgentName.qa
    prompt_name = "qa_criteria"
    limits_key = "qa"

    async def run(self, data: QACriteriaInput, ctx: AgentContext) -> CodeChange:
        return await self.write_criteria_tests(data.criteria, data.architecture, ctx.profile,
                                               data.existing_test_style, ctx)

    generate_contract_tests = staticmethod(generate_contract_tests)

    async def write_criteria_tests(self, criteria: list[AcceptanceCriterion],
                                   arch: ArchitectureSpec | None,
                                   profile: ProjectProfile | None,
                                   existing_test_style: str | None,
                                   ctx: AgentContext) -> CodeChange:
        framework = detect_test_framework(profile)
        test_dir, naming = _NAMING.get(framework, ("tests", "names containing AC-<n>"))
        parts = [language_brief(profile), as_data("criteria", _criteria_text(criteria))]
        if arch is not None:
            parts.append(as_data("contract", spec_digest(None, arch)))
        if existing_test_style:
            parts.append(as_data("test_style", existing_test_style[:1500]))
        parts.append("Write the criteria tests now.")
        values = {"framework": framework, "naming": naming, "test_dir": test_dir}
        output = await self.call_code(ctx, "\n".join(parts), values=values)
        self._check_paths(output)
        wanted = {c.id for c in criteria}
        missing = wanted - criteria_in_names(output.files)
        if missing and ctx.policy.retries.repair_calls > 0:
            output = await self._repair(ctx, output, sorted(missing))
            missing = wanted - criteria_in_names(output.files)
        note = output.handoff_note
        if missing:
            note = (note + "\n" if note else "") + "untested: " + ", ".join(sorted(missing))
        return CodeChange(files=output.files, edits=[], handoff_note=note)

    @staticmethod
    def _check_paths(output: CodeOutput) -> None:
        if output.edits:
            raise OutputRejected("criteria tests must be whole test files, not edits")
        bad = [b.path for b in output.files if not TEST_PATH_RE.search(b.path)]
        if bad:
            raise OutputRejected("criteria tests outside the test folders: "
                                 + ", ".join(bad[:5]))

    async def _repair(self, ctx: AgentContext, output: CodeOutput,
                      missing: list[str]) -> CodeOutput:
        text = (f"No test name contains these criterion ids: {', '.join(missing)}. Reply "
                "with all test files again, every test name containing its id.")
        answer = await self.follow_up(ctx, output.messages, output.raw, text,
                                      prompt_version=output.prompt_version)
        try:
            repaired = parse_code(answer)
        except ParseError:
            return output
        if not repaired.files:
            return output
        self._check_paths(repaired)
        return repaired

    # ---- reports -------------------------------------------------------------------

    @staticmethod
    def report(test_report: TestReport,
               plan: ImplementationPlan | None = None) -> list[BugDraft]:
        groups: dict[str, list[TestFailure]] = {}
        for failure in test_report.failures:
            groups.setdefault(failure.fingerprint, []).append(failure)
        drafts = []
        for fingerprint, failures in groups.items():
            first = failures[0]
            criteria = sorted({f"AC-{int(n)}" for f in failures
                               for n in _AC_IN_NAME_RE.findall(f.test_id)},
                              key=lambda c: int(c.split("-")[1]))
            message = (first.message.strip().splitlines() or ["failed"])[0][:100]
            more = f" (+{len(failures) - 1} more)" if len(failures) > 1 else ""
            tail = "\n".join(first.trace_tail.splitlines()[-10:])
            where = f"{first.file}:{first.line}" if first.file else "unknown location"
            description = redact(
                f"Failing tests: {', '.join(f.test_id for f in failures)}\n"
                f"Location: {where}\nMessage: {first.message.strip()[:500]}\n"
                f"Trace (last lines):\n{tail}", "report").text
            title = redact(f"{first.test_id} fails: {message}{more}", "report").text
            drafts.append(BugDraft(title=title,
                                   description=description, fingerprint=fingerprint,
                                   criteria_ids=criteria,
                                   suspected_task_id=_owner(failures, plan, criteria)))
        return drafts


__all__ = ["CONTRACT_FILE", "QAEngineer", "criteria_in_names", "extract_test_names",
           "generate_contract_tests", "is_fastapi"]
