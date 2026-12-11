"""T03-12a: secret scan of the workspace; redacted snippets, outline and digest
(AC-M03-12). Every secret in fixtures/repos/secrets_repo is a fake value."""

from __future__ import annotations

import shutil

import pytest

from factory.core.policy import Features
from factory.onboarding.database import analyse_database
from factory.onboarding.detect import detect
from factory.onboarding.index import build_index, locate, read_snippet
from factory.onboarding.outline import build_outline
from factory.onboarding.secrets_scan import counts, scan_workspace
from factory.sandbox.profiles import LanguageRegistry

from .conftest import CONFIG_DIR, REPOS, tree_digest

VALUES = ("sk-FAKEtestKey0123456789abcdefABCDEF", "Sunset-Lake-2026", "FakePassw0rd-123")


@pytest.fixture
def workspace(tmp_path):
    base = tmp_path / "base"
    shutil.copytree(REPOS / "secrets_repo", base)
    return base


def test_ac_m03_12_three_findings_with_paths_and_lines(workspace):
    findings = scan_workspace(workspace)
    assert [(f.kind.value, f.path, f.line) for f in findings] == [
        ("api_key", "app/client.py", 3),
        ("password", "config/settings.yaml", 4),
        ("connection_string", "db/schema.sql", 1)]
    assert all(f.location == "file" for f in findings)
    assert counts(findings) == {"api_key": 1, "connection_string": 1, "password": 1}
    dumped = "".join(f.model_dump_json() for f in findings)
    for value in VALUES:
        assert value not in dumped


def test_ac_m03_12_prompt_text_is_redacted_and_files_unchanged(workspace):
    before = tree_digest(workspace)
    findings = scan_workspace(workspace)
    index = build_index(workspace, "fp")
    snippet = read_snippet(locate(index, ["headers"])[0], context=5)
    assert "API_KEY = " in snippet and "[REDACTED:api_key_1]" in snippet
    database = analyse_database(workspace)
    registry = LanguageRegistry(CONFIG_DIR, Features())
    outline = build_outline(workspace, detect(workspace, registry), index, database)
    assert database.digest == "accounts(id PK, email UQ)"
    for text in (snippet, outline, database.digest, index.model_dump_json()):
        for value in VALUES:
            assert value not in text
    assert tree_digest(workspace) == before          # nothing in the workspace changed
    assert len(findings) == 3


def test_env_files_from_a_clone_are_scanned_but_not_indexed(workspace):
    (workspace / ".env").write_text("DB_PASSWORD=Sunset-Lake-2026\n", encoding="utf-8")
    findings = scan_workspace(workspace)
    assert ("password", ".env", 1) in [(f.kind.value, f.path, f.line) for f in findings]
    assert ".env" not in {f.path for f in build_index(workspace, "fp").files}


def test_binary_and_dependency_files_skipped(workspace):
    (workspace / "blob.bin").write_bytes(b"\x00\x01" + VALUES[0].encode())
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "x.js").write_text(f'k = "{VALUES[0]}"\n', encoding="utf-8")
    assert len(scan_workspace(workspace)) == 3
