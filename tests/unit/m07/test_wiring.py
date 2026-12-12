"""M08 integration gaps closed: the worker runs M07's jobs, `build_deps` wires the notifier,
and github_pr, local_writeback and notifications work end to end through the worker and the
alert service with mocked transports (a local bare repository, a mocked GitHub API, a mocked
Slack hook). No network."""

from __future__ import annotations

import json

import yaml

from factory.core.settings import get_settings
from factory.delivery import build_delivery, github
from factory.delivery.notify import NullNotifier, SlackNotifier, build_notifier
from factory.orchestration.alerts import AlertService
from factory.orchestration.deps import build_deps
from factory.orchestration.worker import Worker
from factory.schemas.runs import Job, JobKind

from .conftest import ROOT, make_run, passing, with_features
from .test_github import Api, cfg, setup
from .test_notify import HOOK, Hook
from .test_writeback import ORIGINAL, local_run, tree


async def drain(deps) -> None:
    async with Worker(deps, "w-test") as worker:
        await worker.run_until_idle()


# ---- (a) worker dispatch ---------------------------------------------------------------------

async def test_worker_runs_a_push_branch_job_and_opens_the_pr(deps, tmp_path, monkeypatch):
    _bare, _uri, run, state, _d = setup(deps, tmp_path)
    api = Api()
    monkeypatch.setattr(github, "config_from_settings", lambda **_: cfg(api))
    job = deps.jobs.enqueue(JobKind.push_branch, {"run_id": run.id, "open_pr": True})
    await drain(deps)
    assert deps.jobs.get(job.id).status == "done"
    assert deps.deliveries.get(run.id).pr_url == "https://github.com/acme/notes/pull/7"
    (request,) = api.requests
    assert request.url.path == "/repos/acme/notes/pulls"
    assert f"factory/{state['epic_key'].lower()}" in json.loads(request.content)["head"]


async def test_worker_runs_a_write_back_job_only_when_confirmed(deps, tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", str(allowed))
    get_settings.cache_clear()
    folder, run = local_run(deps, allowed, git_repo=True)
    unconfirmed = deps.jobs.enqueue(JobKind.write_back, {"run_id": run.id})
    await drain(deps)
    assert deps.jobs.get(unconfirmed.id).status == "failed"      # refused, never "done"
    assert tree(folder) == ORIGINAL
    confirmed = deps.jobs.enqueue(JobKind.write_back, {"run_id": run.id, "confirm": True})
    await drain(deps)
    assert deps.jobs.get(confirmed.id).status == "done"
    branch = f"factory/{deps.runs.get(run.id).epic_key.lower()}"
    assert branch in __import__("subprocess").run(
        ["git", "branch", "--list", branch], cwd=folder, capture_output=True, text=True).stdout


async def test_worker_fails_an_unknown_job_kind_instead_of_marking_it_done(deps):
    worker = Worker(deps, "w-test")
    job = Job.model_construct(id="j-unknown", kind="not_a_kind", payload={}, status="running",
                              attempts=1)
    try:
        await worker.handle(job)
    except ValueError as exc:
        assert "unknown job kind" in str(exc)
    else:
        raise AssertionError("an unknown job kind must raise")
    # and through the job runner, the job is marked failed
    seen = {}
    deps.jobs.fail = lambda job_id, worker_id, payload=None: seen.update(failed=job_id)
    deps.jobs.complete = lambda job_id, worker_id: seen.update(done=job_id)
    await worker._run_job(job)
    assert seen == {"failed": "j-unknown"}


# ---- (b) build_deps sets the notifier ----------------------------------------------------------

def _config_dir(tmp_path, notifications: bool):
    import shutil

    config = tmp_path / "config"
    shutil.copytree(ROOT / "config", config)
    policy = yaml.safe_load((config / "policy.yaml").read_text(encoding="utf-8"))
    policy["features"]["notifications"] = notifications
    (config / "policy.yaml").write_text(yaml.safe_dump(policy), encoding="utf-8")
    return config


def test_build_deps_sets_the_notifier_only_when_the_flag_is_on(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", HOOK)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    for flag in (False, True):
        monkeypatch.setenv("FACTORY_CONFIG_DIR", str(_config_dir(tmp_path / f"c{flag}", flag)))
        get_settings.cache_clear()
        deps = build_deps()
        try:
            if flag:
                assert isinstance(deps.notifier, SlackNotifier)
            else:
                assert deps.notifier is None
        finally:
            deps.conn.close()


# ---- (c) notifications end to end -----------------------------------------------------------

def test_an_alert_reaches_the_slack_hook_through_the_alert_service(deps):
    from factory.schemas.alerts import AlertKind

    hook = Hook()
    with_features(deps, notifications=True)
    deps.notifier = build_notifier(deps.policy, _settings_with_hook(), transport=hook.transport)
    run, _state = make_run(deps)
    AlertService(deps).raise_alert(
        run.id, AlertKind.low_pass_rate, question="Pass rate is 50%. Deliver?",
        evidence="x", options=["deliver", "stop"], default_option="deliver")
    (request,) = hook.requests
    assert "alert 10" in json.loads(request.content)["text"]


def test_delivery_summary_reaches_the_slack_hook(deps):
    hook = Hook()
    with_features(deps, notifications=True)
    deps.notifier = build_notifier(deps.policy, _settings_with_hook(), transport=hook.transport)
    run, state = make_run(deps)
    state["test_report"] = passing()
    build_delivery(run.id, state, deps)
    assert len(hook.requests) == 1
    assert "Delivery ready" in json.loads(hook.requests[0].content)["text"]


def test_flag_off_sends_nothing_and_never_raises(deps):
    deps.notifier = NullNotifier()
    run, state = make_run(deps)
    state["test_report"] = passing()
    assert build_delivery(run.id, state, deps).zip_path


def _settings_with_hook():
    from pydantic import SecretStr

    class S:
        slack_webhook_url = SecretStr(HOOK)
        alert_email_smtp_host = None
        alert_email_to = None
        alert_email_from = None
        alert_email_smtp_password = None
    return S()
