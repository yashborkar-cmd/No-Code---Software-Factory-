"""AC-M06-01: every page renders with seeded data, with all flags off and all flags on."""

from __future__ import annotations

import re
from html import unescape

import pytest

ALL_ON = dict(sse=True, drag_drop=True, strategy_comparison=True, github_pr=True,
              local_writeback=True)
SKIP = ("/docs", "/redoc", "/openapi.json", "/static/", "/events", "#")
HREF = re.compile(r'href="([^"]+)"')


def crawl(client, start="/"):
    seen, queue, bad = set(), [start], []
    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        r = client.get(url)
        if r.status_code >= 400:
            bad.append((url, r.status_code))
            continue
        if "text/html" not in r.headers.get("content-type", ""):
            continue
        for href in HREF.findall(r.text):
            href = unescape(href)
            if href.startswith("/") and not href.startswith(SKIP) and "//" not in href[1:]:
                queue.append(href)
    return seen, bad


@pytest.mark.parametrize("flags", [{}, ALL_ON], ids=["flags-off", "flags-on"])
def test_ac_m06_01_all_pages_render_with_seeded_data(make, flags):
    client = make(**flags)
    seen, bad = crawl(client)
    assert bad == []
    for expected in ("/", "/projects/demo-leave", "/tickets/LM-5", "/alerts/demo-alert-1",
                     "/runs/demo-run-1/delivery", "/runs/demo-run-1/metrics", "/metrics",
                     "/projects/demo-leave/epics/new"):
        assert expected in seen, expected
    assert len([u for u in seen if u.startswith("/tickets/")]) >= 9


def test_every_page_has_a_title_and_no_template_leftovers(make):
    client = make(**ALL_ON)
    seen, _ = crawl(client)
    for url in seen:
        html = client.get(url).text
        assert "<title>" in html and "{{" not in html and "{%" not in html, url
        assert "Traceback" not in html and "Undefined" not in html, url


def test_no_page_prints_a_dollar_zero_for_unknown_cost(make):
    client = make(**ALL_ON)
    seen, _ = crawl(client)
    zero = re.compile(r"\$0(?:\.0+)?(?![\d.])")
    assert [u for u in seen if zero.search(client.get(u).text)] == []
