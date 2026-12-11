"""T07-05 (AC-M07-04, AC-M07-08): branch push and pull request against a local bare
repository and a mocked GitHub API. No network."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest

from factory.delivery import build_delivery, github
from factory.delivery.actions import push_branch_for_run
from factory.delivery.errors import DeliveryError, OutgoingBlocked
from factory.onboarding.sources import clone_github, copy_workspace
from factory.orchestration.workspaces import RunWorkspace
from factory.storage.repos import EventLog

from .conftest import FAKE_KEY, bare_remote, git, make_run, passing, with_features, write

TOKEN = "ghp_TESTTOKEN0123456789abcdefghijklmnopq"


class Api:
    """A mocked GitHub API: records requests, answers 201 with a PR URL."""

    def __init__(self, status: int = 201) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 201:
            return httpx.Response(self.status, json={"message": f"Bad credentials {TOKEN}"})
        return httpx.Response(201, json={"html_url": "https://github.com/acme/notes/pull/7"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def cfg(api: Api, **over) -> github.GithubConfig:
    return github.GithubConfig(token=TOKEN, repo=("acme", "notes"), transport=api.transport,
                               **over)


def setup(deps, tmp_path, *, main_extra: dict | None = None, report=True, state_over=None):
    """A GitHub-sourced run whose base is a real clone of the local bare repository."""
    bare, uri = bare_remote(tmp_path)
    with_features(deps, github_pr=True)
    run, state = make_run(deps, kind="github", url=uri, base={}, main={})
    ws = RunWorkspace(deps.workspaces_root, run.project_id, run.id)
    clone_github(uri, None, ws.base, limits=deps.policy.limits)
    copy_workspace(ws.base, ws.main)
    write(ws.main, "app/main.py", "print(1)\nprint(2)\n")
    write(ws.main, "app/notes.py", "NOTES = []\n")
    for rel, text in (main_extra or {}).items():
        write(ws.main, rel, text)
    state.update(state_over or {})
    if report:
        state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    return bare, uri, run, state, delivery


def test_ac_m07_04_branch_pushed_and_pr_opened_with_the_expected_request(deps, tmp_path):
    bare, _uri, run, state, _d = setup(deps, tmp_path)
    before = git(bare, "rev-parse", "main")
    api = Api()
    delivery = push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(api))
    branch = f"factory/{state['epic_key'].lower()}"
    assert delivery.branch == branch
    assert delivery.pr_url == "https://github.com/acme/notes/pull/7"
    assert deps.deliveries.get(run.id).pr_url == delivery.pr_url
    # the branch has the commit, built on the cloned commit, with the expected message
    assert git(bare, "rev-parse", f"{branch}~1") == before
    assert git(bare, "log", "-1", "--format=%s", branch) == f"{state['epic_key']}: Add notes"
    assert git(bare, "show", f"{branch}:app/main.py") == "print(1)\nprint(2)"
    assert git(bare, "show", f"{branch}:app/notes.py") == "NOTES = []"
    assert git(bare, "show", f"{branch}:README.md") == "# app"
    # the default branch is untouched and nothing else was created
    assert git(bare, "rev-parse", "main") == before
    assert sorted(git(bare, "for-each-ref", "--format=%(refname:short)",
                      "refs/heads").split()) == sorted(["main", branch])
    # the PR request
    (request,) = api.requests
    assert request.method == "POST" and request.url.path == "/repos/acme/notes/pulls"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    body = json.loads(request.content)
    assert body["title"] == f"{state['epic_key']}: Add notes"
    assert body["head"] == branch and body["base"] == "main"
    assert body["draft"] is False                          # no labels on this delivery
    assert "## Summary" in body["body"] and "## Criteria and tests" in body["body"]
    assert "## Metrics" not in body["body"]


def test_ac_m07_04_pr_is_a_draft_when_the_delivery_has_a_label(deps, tmp_path):
    _bare, _uri, run, _state, delivery = setup(deps, tmp_path, report=False)
    assert [lb.value for lb in delivery.labels] == ["unverified"]
    api = Api()
    push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(api))
    body = json.loads(api.requests[0].content)
    assert body["draft"] is True and "unverified" in body["body"]


def test_ac_m07_04_token_never_appears_in_logs_events_or_files(deps, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    bare, _uri, run, _state, _d = setup(deps, tmp_path)
    delivery = push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(Api()))
    assert TOKEN not in caplog.text
    assert TOKEN not in repr([e.data for e in EventLog(deps.conn).since(run.project_id)])
    assert TOKEN not in delivery.model_dump_json()
    assert TOKEN not in (bare / "config").read_text()
    assert TOKEN not in (RunWorkspace(deps.workspaces_root, run.project_id, run.id).base
                         / ".git" / "config").read_text()


def test_token_goes_in_a_header_never_in_the_url():
    from factory.delivery.gitcmd import auth_env

    got = auth_env("https://github.com/acme/notes", TOKEN)
    assert got["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    assert got["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic ")
    assert auth_env("https://example.com/acme/notes", TOKEN) == {}      # not a GitHub host
    assert auth_env("https://github.com/acme/notes", None) == {}


def test_existing_branch_gets_a_numeric_suffix_and_is_never_overwritten(deps, tmp_path):
    bare, _uri, run, state, _d = setup(deps, tmp_path)
    wanted = f"factory/{state['epic_key'].lower()}"
    git(bare, "branch", wanted, "main")
    taken = git(bare, "rev-parse", wanted)
    delivery = push_branch_for_run(deps, run.id, open_pr=False, cfg=cfg(Api()))
    assert delivery.branch == f"{wanted}-2" and delivery.pr_url is None
    assert git(bare, "rev-parse", wanted) == taken


def test_second_push_request_is_a_no_op_and_pr_can_follow_the_push(deps, tmp_path):
    bare, _uri, run, _state, _d = setup(deps, tmp_path)
    api = Api()
    first = push_branch_for_run(deps, run.id, open_pr=False, cfg=cfg(api))
    assert api.requests == [] and first.pr_url is None
    again = push_branch_for_run(deps, run.id, open_pr=False, cfg=cfg(api))
    assert again.branch == first.branch
    with_pr = push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(api))
    assert with_pr.branch == first.branch and with_pr.pr_url and len(api.requests) == 1
    assert len(git(bare, "for-each-ref", "refs/heads").splitlines()) == 2


def test_ac_m07_08_introduced_secret_blocks_the_push(deps, tmp_path):
    bare, _uri, run, _state, delivery = setup(
        deps, tmp_path, main_extra={"app/cfg.py": f'API_KEY = "{FAKE_KEY}"\n'})
    assert "unsafe" in [lb.value for lb in delivery.labels]
    api = Api()
    with pytest.raises(OutgoingBlocked):
        push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(api))
    assert api.requests == []
    assert git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads") == "main"
    stored = deps.deliveries.get(run.id)
    assert stored.branch is None and "unsafe" in [lb.value for lb in stored.labels]


def test_flag_off_and_wrong_source_are_refused(deps, tmp_path):
    _bare, _uri, run, _state, _d = setup(deps, tmp_path)
    with_features(deps, github_pr=False)
    with pytest.raises(DeliveryError, match="turned off"):
        push_branch_for_run(deps, run.id, open_pr=False, cfg=cfg(Api()))
    with_features(deps, github_pr=True)
    other, other_state = make_run(deps, key="OT")                  # a "new" project
    other_state["test_report"] = passing()
    build_delivery(other.id, other_state, deps)
    with pytest.raises(DeliveryError, match="GitHub"):
        push_branch_for_run(deps, other.id, open_pr=False, cfg=cfg(Api()))


def test_api_failure_keeps_the_pushed_branch_and_hides_the_token(deps, tmp_path):
    _bare, _uri, run, _state, _d = setup(deps, tmp_path)
    with pytest.raises(DeliveryError) as info:
        push_branch_for_run(deps, run.id, open_pr=True, cfg=cfg(Api(status=401)))
    assert "401" in str(info.value) and TOKEN not in str(info.value)
    stored = deps.deliveries.get(run.id)
    assert stored.branch and stored.pr_url is None                 # branch kept, PR retryable
    events = [e for e in EventLog(deps.conn).since(run.project_id)
              if e.kind == "delivery.action_failed"]
    assert events and TOKEN not in repr(events[0].data)


def test_auto_pr_runs_only_with_flag_and_the_runs_option(deps, tmp_path, monkeypatch):
    api = Api()
    monkeypatch.setattr(github, "config_from_settings", lambda **kw: cfg(api))
    _bare, _uri, run, state, _d = setup(deps, tmp_path)             # no auto_pr: no push
    assert deps.deliveries.get(run.id).branch is None and api.requests == []
    state["auto_pr"] = True
    delivery = build_delivery(run.id, state, deps)
    assert delivery.branch and delivery.pr_url and len(api.requests) == 1
    with_features(deps, github_pr=False)
    state2 = {**state}
    again = build_delivery(run.id, state2, deps)                      # flag off: not repeated
    assert len(api.requests) == 1 and again.branch is None


def test_auto_pr_failure_does_not_fail_the_delivery(deps, tmp_path, monkeypatch):
    monkeypatch.setattr(github, "config_from_settings", lambda **kw: cfg(Api(status=500)))
    _bare, _uri, run, state, _d = setup(deps, tmp_path)
    state["auto_pr"] = True
    delivery = build_delivery(run.id, state, deps)
    assert Path(delivery.report_path).is_file() and delivery.zip_path


# ---- helpers ---------------------------------------------------------------------------------

@pytest.mark.parametrize("url,expected", [
    ("https://github.com/acme/notes", ("acme", "notes")),
    ("https://github.com/acme/notes.git", ("acme", "notes")),
    ("https://github.com/acme/notes/", ("acme", "notes")),
])
def test_parse_repo_accepts_github_urls(url, expected):
    assert github.parse_repo(url) == expected


@pytest.mark.parametrize("url", [
    "https://gitlab.com/acme/notes", "http://github.com/acme/notes",
    "https://github.com/acme", "https://github.com/acme/notes/tree/main",
    "https://github.com.evil.example/acme/notes", "file:///tmp/x", "git@github.com:a/b.git",
    "https://github.com/ac me/notes",
])
def test_parse_repo_rejects_everything_else(url):
    with pytest.raises(DeliveryError):
        github.parse_repo(url)


def test_enterprise_host_is_allowed_only_when_configured():
    url = "https://git.corp.example/acme/notes"
    with pytest.raises(DeliveryError):
        github.parse_repo(url)
    assert github.parse_repo(url, "git.corp.example") == ("acme", "notes")


def test_branch_names():
    assert github.branch_name("LM-12") == "factory/lm-12"
    name = github.branch_name("A B/../c")
    assert name.startswith("factory/") and ".." not in name and " " not in name
    assert github.branch_name("") == "factory/run"
