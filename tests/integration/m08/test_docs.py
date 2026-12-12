"""T08-02 and T08-11: the README and the demo script stay true: the commands and files they
name exist, and the demo's request texts are the ones the fixtures answer."""

from __future__ import annotations

import re
from pathlib import Path

from benchmarks.tasks import load_tasks
from tests.integration.m08.test_demo_mode import CALENDAR_REQUEST, SUMMARY_REQUEST

ROOT = Path(__file__).resolve().parents[3]
README = (ROOT / "README.md").read_text(encoding="utf-8")
DEMO = (ROOT / "docs" / "demo.md").read_text(encoding="utf-8")


def test_readme_has_the_quick_start_and_the_development_commands():
    for needle in ("scripts\\setup.ps1", "sh scripts/setup.sh", "docker compose up --build",
                   "http://127.0.0.1:8000", "pytest -m \"not docker\"", "ruff check",
                   "python -m factory.storage.migrate", "python -m factory.web",
                   "python -m benchmarks.run", "scripts/probe_provider.py"):
        assert needle in README, needle
    for service in ("web", "worker", "broker", "reaper", "egress-proxy"):
        assert f"`{service}`" in README, service


def test_every_file_the_readme_and_demo_link_to_exists():
    for text in (README, DEMO):
        for target in re.findall(r"\]\(([^)#:]+?)\)", text):
            assert (ROOT / target).exists(), target
        for target in re.findall(r"`((?:docs|specs|scripts|config|fixtures|benchmarks)/[\w./-]+)`",
                                 text):
            if "*" in target or target.endswith("/"):
                continue
            assert (ROOT / target).exists(), target


def test_the_demo_uses_the_requests_the_fixtures_answer():
    assert SUMMARY_REQUEST in DEMO and CALENDAR_REQUEST in DEMO
    new_app = next(t for t in load_tasks() if t.id == "new-app-leave-management")
    assert new_app.request in DEMO


def test_the_demo_has_the_six_steps_with_clicks_fallbacks_and_talking_points():
    for step in range(1, 7):
        assert re.search(rf"^### {step}\. ", DEMO, re.MULTILINE), step
    for needle in ("*Click:*", "*Say:*", "If something goes wrong", "Talking points", "Cost:",
                   "Autonomy:", "Safety:", "replay_demo", "mock_demo", "(0:00 to 0:30)",
                   "(4:15 to 5:00)"):
        assert needle in DEMO, needle
