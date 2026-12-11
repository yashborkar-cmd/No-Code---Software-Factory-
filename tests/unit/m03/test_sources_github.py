"""T03-02: GitHub clone at a branch, SHA recorded, token never exposed (AC-M03-01).

The "GitHub" repository is a local bare repository served over file://; no network.
"""

from __future__ import annotations

import base64
import logging
import subprocess

import pytest

from factory.core.policy import Limits
from factory.onboarding import sources
from factory.onboarding.sources import SourceError, SourceRefused, clone_github

from .gitutil import git, make_bare_repo

FAKE_TOKEN = "ghp_" + "Zx9" * 12  # fake, matches the GitHub token shape


@pytest.fixture
def remote(tmp_path):
    return make_bare_repo(tmp_path)


def test_ac_m03_01_clone_default_branch_records_sha(remote, tmp_path):
    url, shas = remote
    result = clone_github(url, None, tmp_path / "base", limits=Limits(), token=None)
    assert result.commit_sha == shas["main"]
    assert (tmp_path / "base" / "app.py").is_file()
    assert not (tmp_path / "base" / "feature.py").exists()
    assert result.file_count == 2


def test_ac_m03_01_clone_named_branch(remote, tmp_path):
    url, shas = remote
    result = clone_github(url, "feature", tmp_path / "base", limits=Limits(), token=None)
    assert result.commit_sha == shas["feature"]
    assert (tmp_path / "base" / "feature.py").is_file()
    # shallow: one commit only
    assert git(tmp_path / "base", "rev-list", "--count", "HEAD") == "1"


def test_ac_m03_01_token_never_in_remote_logs_or_config(remote, tmp_path, caplog):
    url, _ = remote
    caplog.set_level(logging.DEBUG)
    clone_github(url, "main", tmp_path / "base", limits=Limits(), token=FAKE_TOKEN)
    base = tmp_path / "base"
    assert git(base, "remote", "get-url", "origin") == url
    config = (base / ".git" / "config").read_text(encoding="utf-8")
    assert FAKE_TOKEN not in config and "extraHeader" not in config
    assert FAKE_TOKEN not in caplog.text
    for path in (base / ".git").rglob("*"):
        if path.is_file():
            assert FAKE_TOKEN.encode() not in path.read_bytes(), path


def test_ac_m03_01_token_never_in_errors(remote, tmp_path, caplog):
    url, _ = remote
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SourceError) as info:
        clone_github(url, "no-such-branch", tmp_path / "base", limits=Limits(),
                     token=FAKE_TOKEN)
    assert FAKE_TOKEN not in str(info.value)
    assert FAKE_TOKEN not in caplog.text
    assert not (tmp_path / "base").exists()


def test_ac_m03_01_token_sent_as_header_env_not_argv(monkeypatch, tmp_path):
    seen: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(args, **kwargs):
        seen.append((args, kwargs["env"]))
        if "clone" in args:
            (tmp_path / "base").mkdir()
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 0, "a" * 40 + "\n", "")

    monkeypatch.setattr(sources.subprocess, "run", fake_run)
    url = "https://github.com/acme/private-repo.git"
    clone_github(url, "main", tmp_path / "base", limits=Limits(), token=FAKE_TOKEN)
    clone_args, clone_env = seen[0]
    assert all(FAKE_TOKEN not in arg for arg in clone_args)
    assert url in clone_args
    header = clone_env["GIT_CONFIG_VALUE_0"]
    assert clone_env["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    encoded = header.removeprefix("Authorization: Basic ")
    assert base64.b64decode(encoded).decode() == f"x-access-token:{FAKE_TOKEN}"
    # the second git call (rev-parse) gets no token at all
    assert all(FAKE_TOKEN not in v and "GIT_CONFIG" not in k for k, v in seen[1][1].items())


def test_ac_m03_01_token_only_sent_to_github():
    assert sources.git_auth_env("https://gitlab.example.com/a/b.git", FAKE_TOKEN) == {}
    assert sources.git_auth_env("https://github.com/a/b.git", None) == {}
    assert sources.git_auth_env("https://github.com/a/b.git", FAKE_TOKEN)


def test_ac_m03_01_git_stderr_scrubbed(monkeypatch, tmp_path):
    def fake_run(args, **kwargs):
        return subprocess.CompletedProcess(args, 128, "",
                                           f"fatal: auth failed for {FAKE_TOKEN}\n")

    monkeypatch.setattr(sources.subprocess, "run", fake_run)
    with pytest.raises(SourceError) as info:
        clone_github("https://github.com/a/b.git", None, tmp_path / "base",
                     limits=Limits(), token=FAKE_TOKEN)
    assert FAKE_TOKEN not in str(info.value)
    assert "auth failed" in str(info.value)


@pytest.mark.parametrize("url", ["git@github.com:a/b.git", "ssh://github.com/a/b.git",
                                 "http://github.com/a/b.git",
                                 f"https://x:{FAKE_TOKEN}@github.com/a/b.git"])
def test_ac_m03_01_unsupported_or_credentialed_urls_refused(url, tmp_path):
    with pytest.raises(SourceRefused) as info:
        clone_github(url, None, tmp_path / "base", limits=Limits(), token=None)
    assert info.value.reason == "bad_url"
    assert FAKE_TOKEN not in str(info.value)


def test_ac_m03_01_bad_branch_name_refused(tmp_path):
    with pytest.raises(SourceRefused):
        clone_github("https://github.com/a/b.git", "--upload-pack=evil", tmp_path / "b",
                     limits=Limits(), token=None)


def test_safe_url_strips_user_info():
    assert sources.safe_url("https://u:p@github.com/a/b.git") == "https://github.com/a/b.git"
