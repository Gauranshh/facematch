"""Uploads must stop while there is still free space, however many run at once."""
import pytest
from helpers import signup

GB = 1 << 30


@pytest.fixture
def user(env, monkeypatch):
    from app import storage
    c = env["client"].__class__(env["client"].app, base_url="http://testserver")
    r = signup(c, "disk_user")
    if r.status_code == 409:
        r = c.post("/api/auth/login", json={"username": "disk_user", "password": "correct horse"})
    assert r.status_code == 200, r.text
    disk = {"free": 12 * GB}
    monkeypatch.setattr(storage, "free_bytes", lambda: disk["free"])
    yield c, disk
    with env["db"].conn() as conn:
        for row in conn.execute("DELETE FROM uploads WHERE status='open' RETURNING id").fetchall():
            storage.incoming(row["id"]).unlink(missing_ok=True)


def _new(c, size):
    return c.post("/api/uploads", json={"filename": "big.mp4", "size": size})


def test_uploads_already_in_progress_are_counted(user):
    c, _ = user                                  # 12 GB free, 2 GB kept back
    first = _new(c, 6 * GB)
    assert first.status_code == 200
    assert _new(c, 6 * GB).status_code == 507    # fits alone, not together with the first
    c.delete(f"/api/uploads/{first.json()['id']}")
    assert _new(c, 6 * GB).status_code == 200


def test_running_upload_stops_and_resumes(user):
    c, disk = user
    up = _new(c, 10).json()["id"]
    assert c.patch(f"/api/uploads/{up}?offset=0", content=b"12345").status_code == 200
    disk["free"] = 2 * GB                        # something else filled the disk meanwhile
    assert c.patch(f"/api/uploads/{up}?offset=5", content=b"67890").status_code == 507
    assert c.get(f"/api/uploads/{up}").json()["offset"] == 5
    disk["free"] = 12 * GB
    assert c.patch(f"/api/uploads/{up}?offset=5", content=b"67890").json()["offset"] == 10
