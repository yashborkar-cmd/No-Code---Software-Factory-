"""T06-03: projects home and the Add project form (AC-M06-02, AC-M06-03)."""

from __future__ import annotations

from factory.storage.repos import JobQueue, ProjectRepo


def test_home_lists_seeded_project(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Leave management" in r.text and "LM" in r.text
    assert "/projects/demo-leave" in r.text


def test_home_tokens_are_labelled_not_zero(client):
    html = client.get("/").text
    # the seeded classifier call has unknown tokens, one developer call is estimated
    assert "incomplete" in html
    assert "estimated" in html
    assert "$0" not in html


def test_ac_m06_02_add_project_enqueues_onboard_job(client, conn):
    r = client.post("/projects", data={"name": "Billing portal", "source_kind": "new"},
                    follow_redirects=False)
    assert r.status_code == 303
    project = ProjectRepo(conn).get_by_key("BP")
    assert project is not None and project.source.kind.value == "new"
    jobs = [j for j in JobQueue(conn).list() if j.kind.value == "onboard"]
    assert [j.payload for j in jobs] == [{"project_id": project.id}]
    assert r.headers["location"] == f"/projects/{project.id}"


def test_add_github_project_records_url_and_branch(client, conn):
    r = client.post("/projects", data={
        "name": "Demo", "key": "dm", "source_kind": "github",
        "url": "https://github.com/octo/demo.git", "branch": "dev"}, follow_redirects=False)
    assert r.status_code == 303
    p = ProjectRepo(conn).get_by_key("DM")
    assert (p.source.url, p.source.branch) == ("https://github.com/octo/demo.git", "dev")


def test_ac_m06_02_invalid_input_shows_inline_errors(client, conn):
    r = client.post("/projects", data={"name": "", "key": "toolong1", "source_kind": "github",
                                        "url": "http://evil.example/x"})
    assert r.status_code == 422
    for message in ("Give the project a name.", "2 to 5 capital letters", "GitHub repository URL"):
        assert message in r.text
    assert len(ProjectRepo(conn).list()) == 1
    assert JobQueue(conn).list() == []


def test_duplicate_key_is_an_inline_error(client):
    r = client.post("/projects", data={"name": "Other", "key": "LM", "source_kind": "new"})
    assert r.status_code == 422 and "already used" in r.text


def test_github_url_with_credentials_is_rejected(client):
    r = client.post("/projects", data={"name": "X1", "source_kind": "github",
                                        "url": "https://user:pw@github.com/a/b"})
    assert r.status_code == 422


def test_ac_m06_03_local_path_outside_allowed_roots_rejected(client, conn, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    r = client.post("/projects", data={"name": "Local one", "source_kind": "local",
                                        "path": str(outside)})
    assert r.status_code == 422 and "outside the allowed roots" in r.text
    assert len(ProjectRepo(conn).list()) == 1


def test_ac_m06_03_traversal_out_of_allowed_root_rejected(client, seeded):
    sneaky = str(seeded["allowed"] / ".." / "workspaces")
    r = client.post("/projects", data={"name": "Sneaky", "source_kind": "local", "path": sneaky})
    assert r.status_code == 422


def test_local_path_inside_allowed_root_accepted(client, conn, seeded):
    folder = seeded["allowed"] / "app"
    folder.mkdir()
    r = client.post("/projects", data={"name": "Local app", "source_kind": "local",
                                        "path": str(folder)}, follow_redirects=False)
    assert r.status_code == 303
    assert ProjectRepo(conn).get_by_key("LA").source.path == str(folder)
