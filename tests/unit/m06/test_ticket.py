"""T06-05: ticket detail with history and usage."""

from __future__ import annotations

import re

ZERO_DOLLARS = re.compile(r"\$0(?:\.0+)?(?![\d.])")


def test_ticket_detail_shows_fields_links_and_ledger(client):
    html = client.get("/tickets/LM-5").text
    assert "POST /leave and GET /leave endpoints" in html
    assert "AC-1" in html and "AC-2" in html
    assert "Task check" in html                       # ledger state
    assert "is blocked by" in html and "LM-4" in html
    assert "blocks" in html and "LM-6" in html
    assert "is caused by" not in html                 # LM-9 is caused_by LM-5 (reverse)
    assert "causes" in html and "LM-9" in html


def test_comments_are_split_into_handoff_failures_and_comments(client):
    html6 = client.get("/tickets/LM-6").text
    assert "rejection reason is required" in html6
    handoff = html6.split('id="handoff"')[1].split('id="failures"')[0]
    assert "rejection reason is required" in handoff
    html9 = client.get("/tickets/LM-9").text
    failures = html9.split('id="failures"')[1].split('id="comments"')[0]
    assert "409 expected" in failures
    html10 = client.get("/tickets/LM-10").text
    parked = html10.split('id="failures"')[1].split('id="comments"')[0]
    assert "Parked after 2 fix attempts" in parked
    html4 = client.get("/tickets/LM-4").text
    assert "Merged after full test run" in html4.split('id="comments"')[1].split('id="history"')[0]


def test_history_lists_events(client):
    html = client.get("/tickets/LM-5").text
    history = html.split('id="history"')[1].split('id="usage"')[0]
    assert "created" in history and "comment" in history


def test_usage_rows_label_sources_and_unknown_cost(client):
    html = client.get("/tickets/LM-5").text
    usage = html.split('id="usage"')[1]
    assert "estimated" in usage and "provider" in usage
    assert "unknown" in usage                         # the estimated call has no known cost
    assert not ZERO_DOLLARS.search(html)
    html1 = client.get("/tickets/LM-1").text
    assert "unknown" in html1.split('id="usage"')[1]  # classifier: no token counts


def test_cache_hit_row_is_shown(client):
    assert "hit" in client.get("/tickets/LM-4").text.split('id="usage"')[1]


def test_unknown_ticket_404(client):
    assert client.get("/tickets/LM-999").status_code == 404
