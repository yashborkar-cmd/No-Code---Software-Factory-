"""T06-08: delivery page with labels, preview, criteria table, diff, downloads."""

from __future__ import annotations

import zipfile
from datetime import timedelta

import pytest

from factory.core.interfaces import PreviewHandle
from factory.schemas import Delivery, utcnow
from factory.storage.repos import DeliveryRepo, PreviewRepo

REPORT = """# Delivery demo-run-1

Request: leave management
Pass rate: 67%

| Criterion | Result |
|---|---|
| AC-1 | pass |
| AC-2 | pass |
| AC-3 | fail |

Assumptions:
- One approver per employee.
- Leave is counted in whole days.

Metrics: calls=9
"""
PAGE = "/runs/demo-run-1/delivery"


@pytest.fixture
def delivered(seeded, conn):
    folder = seeded["data"] / "deliveries" / "demo-run-1"
    folder.mkdir(parents=True)
    (folder / "report.md").write_text(REPORT, encoding="utf-8")
    with zipfile.ZipFile(folder / "project.zip", "w") as z:
        z.writestr("app.py", "print('hi')\n")
    base = seeded["work"] / "demo-leave" / "base"
    main = seeded["work"] / "demo-leave" / "runs" / "demo-run-1" / "main"
    for root in (base, main):
        (root / "src").mkdir(parents=True)
    (base / "src" / "app.py").write_text("print('one')\nprint('same')\n", encoding="utf-8")
    (main / "src" / "app.py").write_text(
        "print('two')\nprint('same')\n<script>alert(1)</script>\n", encoding="utf-8")
    (main / "src" / "new.py").write_text("x = 1\n", encoding="utf-8")
    (base / "src" / "same.py").write_text("y = 2\n", encoding="utf-8")
    (main / "src" / "same.py").write_text("y = 2\n", encoding="utf-8")
    (main / "src" / "blob.bin").write_bytes(b"\xff\xfe\x00\x01")
    (main / ".env").write_text("SECRET=never-shown", encoding="utf-8")
    DeliveryRepo(conn).save(Delivery(
        run_id="demo-run-1", preview_url="http://localhost:8123",
        zip_path=str(folder / "project.zip"),
        report_path=str(folder / "report.md"), pass_rate=2 / 3,
        labels=["needs_review", "unsafe", "partial", "unverified"], branch="factory/lm",
        pr_url="https://github.com/o/r/pull/7"))
    PreviewRepo(conn).add(PreviewHandle(id="pv1", url="http://localhost:8123", container_id=None,
                                        expires_at=utcnow() + timedelta(minutes=30)),
                          "demo-run-1")
    return seeded


def test_page_without_delivery_says_so(client):
    html = client.get(PAGE).text
    assert "no delivery for this run yet" in html and "waiting human" in html


def test_unknown_run_404(client):
    assert client.get("/runs/nope/delivery").status_code == 404


def test_labels_preview_and_links(delivered, client):
    html = client.get(PAGE).text
    for label in ("Needs review", "Unsafe", "Partial", "Unverified"):
        assert label in html
    assert "http://localhost:8123" in html and "expires in" in html
    assert "factory/lm" in html and "https://github.com/o/r/pull/7" in html
    assert "67%" in html


def test_criteria_table_and_assumptions_from_the_report(delivered, client):
    html = client.get(PAGE).text
    table = html.split('id="criteria"')[1].split("</section>")[0]
    assert all(c in table for c in ("AC-1", "AC-2", "AC-3"))
    assert table.count("badge-green") == 2 and table.count("badge-red") == 1
    assumptions = html.split('id="assumptions"')[1].split("</section>")[0]
    assert "One approver per employee." in assumptions and "whole days" in assumptions


def test_diff_lists_only_changed_files_collapsed(delivered, client):
    html = client.get(PAGE).text
    changes = html.split('id="changes"')[1].split("</section>")[0]
    assert "src/app.py" in changes and "src/new.py" in changes and "src/blob.bin" in changes
    assert "src/same.py" not in changes
    assert "<details>" in changes and "<details open" not in changes
    assert "modified" in changes and "added" in changes and "binary" in changes
    assert "diff_add" in changes and "&lt;script&gt;" in changes
    assert "<script>alert" not in html                    # diff content is escaped
    assert "never-shown" not in html                      # .env files are never read


def test_downloads_serve_the_files(delivered, client):
    zip_r = client.get("/runs/demo-run-1/download/zip")
    assert zip_r.status_code == 200 and zip_r.content[:2] == b"PK"
    rep = client.get("/runs/demo-run-1/download/report")
    assert rep.status_code == 200 and "Delivery demo-run-1" in rep.text
    assert client.get("/runs/demo-run-1/download/other").status_code == 404
    assert 'href="/runs/demo-run-1/download/zip"' in client.get(PAGE).text


def test_download_outside_the_data_folder_is_refused(delivered, client, conn, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    DeliveryRepo(conn).save(Delivery(run_id="demo-run-1", report_path=str(outside),
                                     zip_path=str(outside), pass_rate=None, labels=[],
                                     preview_url=None, branch=None, pr_url=None))
    assert client.get("/runs/demo-run-1/download/report").status_code == 404
    assert "top secret" not in client.get(PAGE).text


def test_parse_report_reads_the_report_the_delivery_module_writes():
    """M07's `report.md`: `##` headings and a four-column criteria table."""
    from factory.web.views_delivery import parse_report

    text = (
        "# Delivery report: LM-1: Add a summary\n\n## Criteria and tests\n\n"
        "| Criterion | Text | Tests | Result |\n|---|---|---|---|\n"
        "| AC-1 | Given any data, when I GET /summary, then I get counts | "
        "tests.test_a::test_ac_1, tests.test_c::test_contract | pass |\n"
        "| AC-2 | Given two requests, then pending is higher | tests.test_a::test_ac_2 | fail |\n\n"
        "## Assumptions\n\n- Only three statuses exist.\n- Days are whole.\n\n## Architecture\n\n"
        "- Stack: FastAPI\n")
    criteria, assumptions = parse_report(text)
    assert criteria == [
        ("AC-1: Given any data, when I GET /summary, then I get counts", "pass"),
        ("AC-2: Given two requests, then pending is higher", "fail")]
    assert assumptions == ["Only three statuses exist.", "Days are whole."]
