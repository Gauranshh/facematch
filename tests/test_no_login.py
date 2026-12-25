"""No-login mode: a fresh install on one PC just opens, and nothing else can get in or be opened up by accident."""
import contextlib
import uuid

import psycopg
import pytest
from conftest import BASE
from helpers import drain, signup, upload

LOCAL = "http://localhost:8000"


@pytest.fixture()
def install(env, monkeypatch, tmp_path_factory):
    """start(login=, bind=, setup=) runs the app, with its real startup, on this test's own empty database."""
    from fastapi.testclient import TestClient

    from app import main
    cfg, dbname = env["config"], "fmtest_" + uuid.uuid4().hex[:8]
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{dbname}"')
    env["db"].close()
    monkeypatch.setattr(cfg, "DATABASE_URL", f"{BASE.rsplit('/', 1)[0]}/{dbname}")
    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path_factory.mktemp("data"))

    @contextlib.contextmanager
    def start(login="", bind="127.0.0.1", setup=""):
        monkeypatch.setattr(cfg, "LOGIN", login)
        monkeypatch.setattr(cfg, "LOCAL_ONLY", bind == "127.0.0.1")
        monkeypatch.setattr(cfg, "SETUP_CODE", setup)
        with TestClient(main.app, base_url=LOCAL) as client:
            yield client
    yield start
    env["db"].close()
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


def other(c, base=LOCAL):
    return c.__class__(c.app, base_url=base)


def accounts(env):
    with env["db"].conn() as d:
        return d.execute("SELECT username, role FROM users ORDER BY id").fetchall()


def test_fresh_install_opens_and_works_without_login(env, install, media_files):
    with install() as c:
        st = c.get("/api/auth/state").json()
        assert st["login"] is False and st["user"]["role"] == "admin" and not st["needs_setup"]
        mid = upload(c, media_files / "portrait.jpg")
        drain(env)
        assert c.get(f"/api/media/{mid}/file").status_code == 200
        assert c.get("/api/stats").json()["faces"] == 1
        assert signup(c, "stranger").status_code == 403
    with install() as c:                                     # restart: same library, still one account
        assert [m["id"] for m in c.get("/api/media").json()["items"]] == [mid]
        assert len(accounts(env)) == 1


@pytest.mark.parametrize("host", ["evil.example", "192.168.1.5:8000", "localhost.evil.example", "abc.trycloudflare.com",
                                  "127.0.0.1.nip.io"])
def test_other_host_names_are_refused(install, host):
    with install() as c:
        for url in ("/api/auth/state", "/api/media", "/api/stats"):
            assert c.get(url, headers={"host": host}).status_code == 403, url
        assert c.post("/api/media/delete", json={"ids": [1]}, headers={"host": host, "origin": f"http://{host}"}).status_code == 403


@pytest.mark.parametrize("header", ["x-forwarded-for", "forwarded", "cf-connecting-ip", "x-forwarded-host", "x-real-ip"])
def test_tunnels_and_proxies_are_refused(install, header):
    with install() as c:
        assert c.get("/api/media", headers={header: "1.2.3.4"}).status_code == 403


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_other_websites_cannot_use_it(install, site):
    with install() as c:
        assert c.get("/api/media", headers={"sec-fetch-site": site}).status_code == 403
        assert c.get("/api/media/1/file", headers={"sec-fetch-site": site}).status_code == 403
        for origin in ("https://evil.example", "http://localhost:3000", "null"):
            assert c.post("/api/media/delete", json={"ids": [1]}, headers={"origin": origin}).status_code == 403
        r = c.get("/api/media", headers={"sec-fetch-site": "same-origin"})
        assert r.status_code == 200 and r.headers["cross-origin-resource-policy"] == "same-origin"


def test_all_names_for_this_pc_work(install):
    with install() as c:
        for host in ("localhost", "localhost:9000", "127.0.0.1:8000", "[::1]:8000"):
            assert c.get("/api/media", headers={"host": host}).status_code == 200, host


@pytest.mark.parametrize("kw", [{"login": "1"}, {"bind": "0.0.0.0"}, {"bind": ""}, {"login": "0", "bind": "0.0.0.0"}, {"setup": "secret"}])
def test_shared_or_configured_installs_ask_for_login(env, install, kw):
    with install(**kw) as c:
        st = c.get("/api/auth/state").json()
        assert st["login"] and st["needs_setup"] and st["user"] is None
        assert c.get("/api/media").status_code == 401 and accounts(env) == []


def test_update_keeps_the_login_and_library(env, install, media_files):
    with install(login="1") as c:                             # an install from before no-login mode existed
        assert signup(c, "gina").status_code == 200
        mid = upload(c, media_files / "coffee.jpg")
    with install() as c:
        assert c.get("/api/media").status_code == 401 and c.get("/api/auth/state").json()["login"]
        assert c.post("/api/auth/login", json={"username": "gina", "password": "correct horse"}).status_code == 200
        assert [m["id"] for m in c.get("/api/media?status=").json()["items"]] == [mid]
        assert [u["username"] for u in accounts(env)] == ["gina"]
    with install(login="0") as c:                             # the one account may switch its login off on purpose
        assert [m["id"] for m in c.get("/api/media").json()["items"]] == [mid]


def test_several_accounts_are_never_opened(install):
    with install(login="1") as c:
        signup(c, "gina"); signup(other(c), "hugo")
    for login in ("", "0"):
        with install(login=login) as c:
            assert c.get("/api/media").status_code == 401 and c.get("/api/auth/state").json()["login"]


def test_setting_a_password_turns_the_login_on(env, install):
    with install() as c:
        assert c.post("/api/me/first-password", json={"username": "gina", "new": "short"}).status_code == 422
        assert c.post("/api/me/first-password", json={"username": "gina", "new": "correct horse"}).status_code == 200
        assert c.get("/api/auth/state").json()["user"]["username"] == "gina"         # this browser stays signed in
        o = other(c)
        assert o.get("/api/media").status_code == 401
        assert o.post("/api/auth/login", json={"username": "gina", "password": "correct horse"}).status_code == 200
        assert o.post("/api/me/first-password", json={"username": "x_x", "new": "another pass"}).status_code == 409


def test_turning_login_on_first_does_not_expose_the_local_library(install):
    with install():
        pass
    with install(login="1", bind="0.0.0.0") as c:
        st = c.get("/api/auth/state").json()
        assert st["user"] is None and not st["needs_setup"] and not st["has_password"]
        for pw in ("!", "", "owner"):
            assert c.post("/api/auth/login", json={"username": "owner", "password": pw}).status_code == 401
        assert signup(c, "stranger").status_code == 200       # sign-up gives an ordinary, separate account
        assert c.get("/api/auth/state").json()["user"]["role"] == "member"
        assert c.get("/api/media").json()["items"] == []


def test_import_folder_needs_no_user_name(env, install, media_files, tmp_path):
    import shutil

    from app import import_folder
    shutil.copy(media_files / "coffee.jpg", tmp_path / "a.jpg")
    with install() as c:
        import_folder.main([str(tmp_path)])
        assert [m["name"] for m in c.get("/api/media").json()["items"]] == ["a.jpg"]
