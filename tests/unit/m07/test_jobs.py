"""The worker hand-off for M06's `push_branch` and `write_back` jobs."""

from __future__ import annotations

import pytest

from factory.delivery.errors import WritebackRefused
from factory.delivery.jobs import handle_job
from factory.schemas.runs import JobKind

from .conftest import git
from .test_github import Api, cfg, setup
from .test_writeback import ORIGINAL, local_run, tree


def test_push_branch_job_runs_the_push(deps, tmp_path):
    bare, _uri, run, _state, _d = setup(deps, tmp_path)
    api = Api()
    job = deps.jobs.enqueue(JobKind.push_branch, {"run_id": run.id, "open_pr": True})
    assert handle_job(job, deps, cfg=cfg(api)) is True
    assert deps.deliveries.get(run.id).pr_url and len(api.requests) == 1
    assert len(git(bare, "for-each-ref", "refs/heads").splitlines()) == 2


def test_write_back_job_needs_the_confirmation_in_its_payload(deps, tmp_path, monkeypatch):
    from factory.core.settings import get_settings

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", str(allowed))
    get_settings.cache_clear()
    folder, run = local_run(deps, allowed, git_repo=False)
    unconfirmed = deps.jobs.enqueue(JobKind.write_back, {"run_id": run.id})
    with pytest.raises(WritebackRefused):
        handle_job(unconfirmed, deps)
    assert tree(folder) == ORIGINAL
    confirmed = deps.jobs.enqueue(JobKind.write_back, {"run_id": run.id, "confirm": True})
    assert handle_job(confirmed, deps) is True
    assert (folder / "new.py").exists()


def test_other_job_kinds_are_not_ours(deps):
    job = deps.jobs.enqueue(JobKind.cleanup, {"run_id": "x"})
    assert handle_job(job, deps) is False
