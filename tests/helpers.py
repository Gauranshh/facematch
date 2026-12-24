

def signup(client, name="alice", pw="correct horse", **kw):
    return client.post("/api/auth/signup", json={"username": name, "password": pw, "consent": True, **kw})


def upload(client, path, chunk=300_000, name=None):
    """Upload through the real resumable protocol and return the media id."""
    data = path.read_bytes()
    r = client.post("/api/uploads", json={"filename": name or path.name, "size": len(data)})
    assert r.status_code == 200, r.text
    up = r.json()
    off = 0
    while off < len(data):
        part = data[off:off + chunk]
        pr = client.patch(f"/api/uploads/{up['id']}?offset={off}", content=part, headers={"content-type": "application/octet-stream"})
        assert pr.status_code == 200, pr.text
        off = pr.json()["offset"]
    cr = client.post(f"/api/uploads/{up['id']}/complete")
    assert cr.status_code == 200, cr.text
    return cr.json()["media_id"]


def drain(env):
    env["worker"].loop(idle_exit=True)
