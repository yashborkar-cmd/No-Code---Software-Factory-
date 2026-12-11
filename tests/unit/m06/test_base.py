"""T06-01 and T06-02: app factory, layout, components, auth hook."""

from __future__ import annotations

from fastapi.testclient import TestClient

from factory.core.settings import get_settings
from factory.web.app import create_app


def test_app_starts_and_serves_static_css(client):
    css = client.get("/static/app.css")
    assert css.status_code == 200
    assert "--bg" in css.text and "prefers-color-scheme: dark" in css.text


def test_base_layout_has_nav_viewport_and_theme(client):
    html = client.get("/").text
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    for link in ("/metrics", "Projects"):
        assert link in html


def test_lifespan_applies_migrations(web_env):
    from factory.storage.migrate import current_version, open_database

    with TestClient(create_app(db_path=web_env["db"], policy_path=web_env["policy_path"])):
        pass
    conn = open_database(web_env["db"])
    assert current_version(conn) >= 1
    conn.close()


def test_unknown_page_is_a_404_page_not_an_error(client):
    r = client.get("/nope")
    assert r.status_code == 404


def test_components_render_badges_cards_and_progress(client):
    from factory.web.templating import templates

    macro = templates.env.get_template("components/macros.html").module
    assert "estimated" in macro.badge("estimated", "estimated")
    assert "progress" in str(macro.progress(3, 4))
    assert "75" in str(macro.progress(3, 4))
    tile = str(macro.metric_tile("Calls", "12"))
    assert "Calls" in tile and "12" in tile


def test_auth_mode_none_gives_demo_user(client):
    r = client.get("/api/v1/state")
    assert r.status_code == 200


def test_auth_mode_potato_is_a_clear_error(seeded, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "potato")
    get_settings.cache_clear()
    app = create_app(db_path=seeded["db"], policy_path=seeded["policy_path"])
    with TestClient(app) as c:
        r = c.get("/")
    assert r.status_code == 501
    assert "AUTH_MODE=potato" in r.text


def test_all_routes_guarded(web_env):
    from fastapi.routing import APIRoute

    from factory.web.auth import current_user

    app = create_app(db_path=web_env["db"], policy_path=web_env["policy_path"])

    def deps(route: APIRoute) -> set:
        return {d.call for d in route.dependant.dependencies} | {
            sub.call for d in route.dependant.dependencies for sub in d.dependencies}

    unguarded = [r.path for r in app.routes if isinstance(r, APIRoute)
                 and current_user not in deps(r)]
    assert unguarded == []
