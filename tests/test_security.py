import os
import pytest
from helpers import drain, signup, upload


def new_client(env):
    return env["client"].__class__(env["client"].app, base_url="http://testserver")


@pytest.fixture()
def admin(env):
    """An admin client (the first account on a fresh database is the admin)."""
    c = new_client(env)
    r = c.post("/api/auth/login", json={"username": "root_admin", "password": "root-admin-pass"})
    if r.status_code != 200:
        with env["db"].conn() as d:
            first = d.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0
        assert signup(c, "root_admin", "root-admin-pass").status_code == 200
        if not first:   # an earlier test already made the first (admin) account: promote this one for the test
            with env["db"].conn() as d:
                d.execute("UPDATE users SET role='admin' WHERE lower(username)='root_admin'")
    return c


def test_everything_requires_login(env):
    c = new_client(env)
    for method, url in [("get", "/api/media"), ("get", "/api/stats"), ("get", "/api/media/1/thumb"), ("get", "/api/media/1/file"),
                        ("get", "/api/faces/1/crop"), ("post", "/api/uploads"), ("post", "/api/search"), ("get", "/api/admin/overview"),
                        ("post", "/api/export"), ("post", "/api/media/delete")]:
        r = getattr(c, method)(url)
        assert r.status_code in (401, 422), (url, r.status_code)
        if r.status_code == 422:      # validation runs before auth for form bodies: make sure data still isn't returned
            assert "zip" not in r.headers.get("content-type", "")


def test_cross_site_post_is_blocked(env):
    c = new_client(env)
    r = c.post("/api/auth/login", json={"username": "x", "password": "y"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_session_cookie_is_httponly_and_samesite(env):
    c = new_client(env)
    r = signup(c, "cookie_user")
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc


def test_login_is_throttled(env):
    c = new_client(env)
    signup(c, "throttle_me")
    codes = [c.post("/api/auth/login", json={"username": "throttle_me", "password": "wrong-password"}).status_code for _ in range(10)]
    assert 401 in codes and codes[-1] == 429
    # even the right password is refused while locked, so guessing can't continue
    assert c.post("/api/auth/login", json={"username": "throttle_me", "password": "correct horse"}).status_code == 429


def test_signup_can_be_closed_by_admin(env, admin):
    assert admin.post("/api/admin/signup", json={"open": False}).status_code == 200
    try:
        r = signup(new_client(env), "latecomer")
        assert r.status_code == 403
        assert new_client(env).get("/api/auth/state").json()["signup_open"] is False
    finally:
        admin.post("/api/admin/signup", json={"open": True})
    assert signup(new_client(env), "latecomer").status_code == 200


def test_privacy_consent_is_required(env):
    r = new_client(env).post("/api/auth/signup", json={"username": "noconsent", "password": "longenough1", "consent": False})
    assert r.status_code == 400


def test_upload_rejects_bad_types_and_paths(env):
    c = new_client(env)
    signup(c, "uploader1")
    assert c.post("/api/uploads", json={"filename": "virus.exe", "size": 10}).status_code == 415
    assert c.post("/api/uploads", json={"filename": "x.jpg", "size": 0}).status_code == 422
    r = c.post("/api/uploads", json={"filename": "../../../etc/evil.jpg", "size": 5}).json()
    c.patch(f"/api/uploads/{r['id']}?offset=0", content=b"12345")
    mid = c.post(f"/api/uploads/{r['id']}/complete").json()["media_id"]
    with env["db"].conn() as d:
        row = d.execute("SELECT name, path FROM media WHERE id=%s", (mid,)).fetchone()
    assert row["name"] == "evil.jpg" and row["path"].startswith("media/") and ".." not in row["path"]


def test_cannot_touch_someone_elses_upload(env):
    a, b = new_client(env), new_client(env)
    signup(a, "owner_a"); signup(b, "intruder_b")
    up = a.post("/api/uploads", json={"filename": "a.jpg", "size": 3}).json()
    assert b.get(f"/api/uploads/{up['id']}").status_code == 404
    assert b.patch(f"/api/uploads/{up['id']}?offset=0", content=b"abc").status_code == 404
    assert b.post(f"/api/uploads/{up['id']}/complete").status_code == 404


def test_upload_cannot_exceed_declared_size(env):
    c = new_client(env)
    signup(c, "oversize")
    up = c.post("/api/uploads", json={"filename": "a.jpg", "size": 4}).json()
    assert c.patch(f"/api/uploads/{up['id']}?offset=0", content=b"123456789").status_code == 413
    assert c.get(f"/api/uploads/{up['id']}").json()["offset"] == 0


def test_storage_quota_is_enforced(env, admin):
    c = new_client(env)
    signup(c, "quota_user")
    uid = [u for u in admin.get("/api/admin/overview").json()["users"] if u["username"] == "quota_user"][0]["id"]
    assert admin.post(f"/api/admin/users/{uid}/quota", json={"gb": 0.00001}).status_code == 200    # ~10 KB
    assert c.post("/api/uploads", json={"filename": "big.jpg", "size": 50_000}).status_code == 413
    assert c.post("/api/uploads", json={"filename": "ok.jpg", "size": 5_000}).status_code == 200


def test_corrupt_files_fail_cleanly_and_can_be_retried(env, tmp_path):
    c = new_client(env)
    signup(c, "corrupt_user")
    bad = tmp_path / "broken.jpg"; bad.write_bytes(b"this is not a jpeg" * 50)
    badv = tmp_path / "broken.mp4"; badv.write_bytes(os.urandom(4000))
    ids = [upload(c, bad), upload(c, badv)]
    drain(env)
    items = {m["id"]: m for m in c.get("/api/media").json()["items"]}
    for i in ids:
        assert items[i]["status"] == "failed" and items[i]["error"]
    with env["db"].conn() as d:     # permanent errors are not retried over and over
        assert d.execute("SELECT max(attempts) AS a FROM jobs WHERE media_id = ANY(%s)", (ids,)).fetchone()["a"] == 1
    assert c.post("/api/media/retry", json={"ids": ids}).json()["retried"] == 2


def test_deleting_media_removes_files_and_faces(env, media_files):
    c = new_client(env)
    signup(c, "deleter")
    mid = upload(c, media_files / "portrait.jpg")
    drain(env)
    with env["db"].conn() as d:
        path = d.execute("SELECT path FROM media WHERE id=%s", (mid,)).fetchone()["path"]
        assert d.execute("SELECT count(*) AS n FROM faces WHERE media_id=%s", (mid,)).fetchone()["n"] == 1
    assert (env["data"] / path).exists()
    assert c.post("/api/media/delete", json={"ids": [mid]}).json()["deleted"] == 1
    assert not (env["data"] / path).exists()
    with env["db"].conn() as d:
        assert d.execute("SELECT count(*) AS n FROM faces WHERE media_id=%s", (mid,)).fetchone()["n"] == 0


def test_account_deletion_wipes_everything(env, media_files):
    c = new_client(env)
    signup(c, "leaver")
    mid = upload(c, media_files / "coffee.jpg")
    drain(env)
    with env["db"].conn() as d:
        uid = d.execute("SELECT user_id FROM media WHERE id=%s", (mid,)).fetchone()["user_id"]
    assert c.post("/api/me/delete", json={"password": "wrong password"}).status_code == 403
    assert c.post("/api/me/delete", json={"password": "correct horse"}).status_code == 200
    assert not (env["data"] / "media" / str(uid)).exists()
    with env["db"].conn() as d:
        for t in ("media", "faces", "sessions", "uploads"):
            assert d.execute(f"SELECT count(*) AS n FROM {t} WHERE user_id=%s", (uid,)).fetchone()["n"] == 0
    assert c.get("/api/auth/state").json()["user"] is None


def test_password_change_signs_out_other_devices(env):
    a = new_client(env); signup(a, "pwuser")
    b = new_client(env); assert b.post("/api/auth/login", json={"username": "pwuser", "password": "correct horse"}).status_code == 200
    assert a.post("/api/me/password", json={"old": "correct horse", "new": "a brand new pass"}).status_code == 200
    assert b.get("/api/auth/state").json()["user"] is None
    assert a.get("/api/auth/state").json()["user"]["username"] == "pwuser"


def test_search_queries_are_private(env, media_files):
    a, b = new_client(env), new_client(env)
    signup(a, "search_a"); signup(b, "search_b")
    photo = (media_files / "portrait.jpg").read_bytes()
    q = a.post("/api/search/detect", files={"photo": ("q.jpg", photo, "image/jpeg")}).json()["query_id"]
    assert b.post("/api/search", json={"query_id": q}).status_code == 404


def test_no_face_photo_gives_a_helpful_error(env, media_files):
    c = new_client(env); signup(c, "noface_search")
    r = c.post("/api/search/detect", files={"photo": ("q.jpg", (media_files / "coffee.jpg").read_bytes(), "image/jpeg")})
    assert r.status_code == 422 and "No face" in r.json()["detail"]


def test_security_headers(env):
    r = new_client(env).get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_import_folder_links_in_place_and_never_deletes_originals(env, tmp_path, media_files):
    import shutil
    from app import import_folder
    c = new_client(env)
    signup(c, "importer")
    src = tmp_path / "archive" / "trip"
    src.mkdir(parents=True)
    shutil.copy(media_files / "portrait.jpg", src / "a.jpg")
    shutil.copy(media_files / "clip.mp4", src / "b.mp4")
    (src / "notes.txt").write_text("ignored")
    import_folder.main(["--user", "importer", str(tmp_path / "archive")])
    drain(env)
    items = c.get("/api/media").json()["items"]
    assert sorted(m["name"] for m in items) == ["a.jpg", "b.mp4"] and all(m["status"] == "done" for m in items)
    assert items[0]["rel_path"] == "trip"
    assert c.get(f"/api/media/{items[0]['id']}/file").status_code == 200
    import_folder.main(["--user", "importer", str(tmp_path / "archive")])            # second run: nothing new
    assert len(c.get("/api/media").json()["items"]) == 2
    c.post("/api/media/delete", json={"ids": [m["id"] for m in items]})
    assert (src / "a.jpg").exists() and (src / "b.mp4").exists()                      # originals untouched


def test_signup_is_throttled_per_address(env, monkeypatch):
    monkeypatch.setattr(env["config"], "SIGNUP_PER_HOUR", 3)
    c = new_client(env)
    with env["db"].conn() as d:
        d.execute("DELETE FROM rate_events WHERE key LIKE 'signup:%'")
    codes = [signup(c, f"flood{i}_{os.getpid()}").status_code for i in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    with env["db"].conn() as d:
        d.execute("DELETE FROM rate_events WHERE key LIKE 'signup:%'")
