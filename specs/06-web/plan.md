# M06 Web app and board: plan

## Approach

Start from seeded data. Layout and components first, then the board (the demo's centre), then ticket detail, forms, alerts, delivery, metrics, SSE, drag and drop, comparison.

## Files

```
factory/web/__main__.py        uvicorn runner (python -m factory.web)
factory/web/app.py             create_app(), lifespan (migrations), static, templates
factory/web/deps.py            db connection, repos, policy, current_user
factory/web/routes/{home,board,tickets,epics,alerts,delivery,metrics,compare,api,events}.py
factory/web/templates/base.html, home.html, board.html, ticket.html, epic_new.html, alert.html,
                      delivery.html, metrics.html, compare.html, partials/*.html, components/*.html
factory/web/static/app.css, app.js, vendor/htmx.min.js, vendor/htmx-sse.js, vendor/Sortable.min.js
tests/unit/m06/
```

## Dependencies

`fastapi`, `uvicorn[standard]`, `jinja2`, `python-multipart`, `sse-starlette` (or a plain `StreamingResponse`). HTMX 1.9.x and SortableJS 1.15.x, pinned.

## Design notes

- Board query: one query for tickets of the active epic plus a count of open alerts; group by status in Python.
- Partial templates per card and column so SSE and polling swap only what changed.
- SSE generator polls `EventLog.since` every 500 ms server-side; heartbeat every 15 s.
- Forms post with HTMX and render inline validation errors.
- Diff view on the delivery page: server-side `difflib.HtmlDiff` limited to changed files, collapsed by default.
- Use the board look from the design document (type badges: Story violet, Task blue, Bug red, Design aqua).

## Test approach

FastAPI `TestClient` against a seeded temporary database; SSE tested by reading the first events from the stream; layout checks via simple HTML assertions (and manual browser check at two widths).
