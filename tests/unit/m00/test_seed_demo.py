"""T00-19 / AC-M00-11: the demo seed creates a realistic board."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from factory.schemas import TicketStatus, TicketType
from factory.storage.db import connect
from factory.storage.repos import AlertRepo, EventLog, RunRepo, TicketRepo, UsageRepo

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "seed_demo.py"


@pytest.fixture(scope="module")
def seed_module():
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ac_m00_11_seed_contents(tmp_db, seed_module) -> None:
    seed_module.seed(tmp_db)
    project_id = seed_module.PROJECT_ID
    tickets = TicketRepo(tmp_db).list(project_id)
    assert [t.key for t in sorted(tickets, key=lambda t: int(t.key[3:]))] == \
        [f"LM-{i}" for i in range(1, 11)]
    assert len(tickets) >= 8
    epics = [t for t in tickets if t.type == TicketType.epic]
    assert len(epics) == 1
    assert {t.status for t in tickets} == set(TicketStatus)
    assert all(t.epic_key == epics[0].key for t in tickets if t.type != TicketType.epic)
    repo = TicketRepo(tmp_db)
    assert sum(len(repo.links(t.key)) for t in tickets) > 0
    assert sum(len(repo.comments(t.key)) for t in tickets) > 0
    assert repo.blockers("LM-8") == ["LM-6", "LM-7"]
    usage = UsageRepo(tmp_db).for_run(seed_module.RUN_ID)
    assert usage and any(u.cost_usd is None for u in usage)
    alerts = AlertRepo(tmp_db).list_open()
    assert len(alerts) == 1
    assert RunRepo(tmp_db).get(seed_module.RUN_ID).status == "waiting_human"
    assert EventLog(tmp_db).latest_id(project_id) > 0


def test_ac_m00_11_ticket_cost_honest(tmp_db, seed_module) -> None:
    seed_module.seed(tmp_db)
    repo = TicketRepo(tmp_db)
    assert repo.get("LM-5").cost_usd is None  # one call had an unknown cost
    assert repo.get("LM-2").cost_usd == pytest.approx(0.0089)
    assert repo.get("LM-1").cost_usd is None


def test_ac_m00_11_script_runs_and_is_rerunnable(tmp_path: Path) -> None:
    db = tmp_path / "factory.db"
    cmd = [sys.executable, str(SCRIPT), "--db", str(db)]
    first = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert "seeded" in first.stdout
    second = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert "already seeded" in second.stdout
    third = subprocess.run([*cmd, "--reset"], capture_output=True, text=True, check=True)
    assert "seeded:" in third.stdout
    conn = connect(db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 10
    assert conn.execute("SELECT COUNT(*) FROM usage_records").fetchone()[0] == 9
    conn.close()
