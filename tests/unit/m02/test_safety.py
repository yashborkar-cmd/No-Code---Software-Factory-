"""T02-06: static safety scan for four languages (AC-M02-09)."""

import pytest

from factory.sandbox.safety import scan

EXPECTED = {
    "python": ("app.py", {"py_os_system", "py_shell_true", "py_eval", "py_exec", "py_pickle",
                          "py_os_popen", "absolute_path", "secret"}),
    "node": ("server.js", {"node_child_process", "node_eval", "node_new_function",
                           "absolute_path", "secret"}),
    "java": ("Runner.java", {"java_runtime_exec", "java_process_builder", "absolute_path",
                             "secret"}),
    "csharp": ("Runner.cs", {"cs_process_start", "absolute_path", "secret"}),
}


@pytest.mark.parametrize("language", sorted(EXPECTED))
def test_ac_m02_09_flags_every_blocking_pattern(fixtures_dir, language):
    file_name, categories = EXPECTED[language]
    workspace = fixtures_dir / "unsafe" / language
    issues = scan(workspace, language, [file_name])
    found = {i.category for i in issues}
    assert categories <= found, categories - found
    for issue in issues:
        assert issue.file == file_name and issue.source == "static" and issue.line
        if issue.category != "absolute_path":
            assert issue.severity == "blocking"


def test_ac_m02_09_each_marked_line_is_flagged(fixtures_dir):
    """Every line tagged with a rule id in the fixture is flagged with that rule."""
    for language, (file_name, _) in EXPECTED.items():
        path = fixtures_dir / "unsafe" / language / file_name
        lines = path.read_text(encoding="utf-8").splitlines()
        issues = scan(path.parent, language, [file_name])
        flagged = {(i.line, i.category) for i in issues}
        for number, line in enumerate(lines, start=1):
            tag = line.rsplit("//", 1)[-1] if "//" in line else line.rsplit("#", 1)[-1]
            tag = tag.strip()
            if tag in {"secret", "absolute_path"} or tag.startswith(
                    ("py_", "node_", "java_", "cs_")):
                assert (number, tag) in flagged, (file_name, number, tag)


def test_clean_samples_are_not_flagged(fixtures_dir):
    workspace = fixtures_dir / "unsafe" / "clean"
    assert scan(workspace, "python", ["app.py", "server.js"]) == []


def test_secret_value_not_in_issue(fixtures_dir):
    issues = scan(fixtures_dir / "unsafe" / "python", "python", ["app.py"])
    secret = next(i for i in issues if i.category == "secret")
    assert "sk-FAKE" not in secret.model_dump_json()


def test_escaping_path_is_blocking(tmp_path):
    [issue] = scan(tmp_path, "python", ["../outside.py"])
    assert issue.category == "path_escape" and issue.severity == "blocking"


def test_missing_and_binary_files_are_skipped(tmp_path):
    (tmp_path / "blob.py").write_bytes(b"\x00\x01eval(")
    assert scan(tmp_path, "python", ["blob.py", "gone.py"]) == []


def test_unknown_extension_uses_given_language(tmp_path):
    (tmp_path / "script").write_text("import os\nos.system('x')\n", encoding="utf-8")
    assert {i.category for i in scan(tmp_path, "python", ["script"])} == {"py_os_system"}
