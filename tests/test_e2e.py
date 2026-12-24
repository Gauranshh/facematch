import pytest
from helpers import drain, signup, upload


@pytest.fixture(scope="module")
def alice(env, media_files):
    c = env["client"]
    r = signup(c, "alice")
    assert r.status_code == 200, r.text
    ids = {k: upload(c, media_files / f) for k, f in
           {"portrait": "portrait.jpg", "flipped": "portrait_flipped.jpg", "coffee": "coffee.jpg",
            "clip": "clip.mp4", "avi": "old.avi"}.items()}
    drain(env)
    return ids


def test_everything_indexed(env, alice):
    c = env["client"]
    items = {m["id"]: m for m in c.get("/api/media").json()["items"]}
    for k, mid in alice.items():
        assert items[mid]["status"] == "done", (k, items[mid])
    assert items[alice["portrait"]]["faces"] == 1
    assert items[alice["coffee"]]["faces"] == 0
    assert items[alice["clip"]]["duration"] == pytest.approx(12, abs=0.6)
    assert items[alice["avi"]]["proxy"] is True          # old codec got a playable copy
    assert items[alice["clip"]]["proxy"] is False         # H.264 mp4 plays as-is


def _search(c, media_files, **kw):
    r = c.post("/api/search/detect", files={"photo": ("q.jpg", (media_files / "portrait.jpg").read_bytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    qid = r.json()["query_id"]
    r = c.post("/api/search", json={"query_id": qid, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_search_finds_photos_and_video_timestamps(env, alice, media_files):
    res = _search(env["client"], media_files)
    by_id = {x["id"]: x for x in res["results"]}
    assert alice["portrait"] in by_id and alice["flipped"] in by_id
    assert alice["coffee"] not in by_id
    for k in ("clip", "avi"):
        v = by_id[alice[k]]
        assert v["kind"] == "video"
        s = v["spans"][0]
        assert 1500 <= s["start"] <= 4500 and 5500 <= s["end"] <= 8500, s       # face is on screen ~3-7 s
        assert env["client"].get(f"/api/faces/{s['face_id']}/crop").status_code == 200


def test_segments_split_across_jobs(env, alice):
    with env["db"].conn() as c:
        row = c.execute("SELECT segs_total, segs_done FROM media WHERE id=%s", (alice["clip"],)).fetchone()
    assert row["segs_total"] == 3 and row["segs_done"] == 3          # 12 s video / 5 s segments


def test_users_are_isolated(env, alice, media_files):
    c2 = env["client"].__class__(env["client"].app, base_url="http://testserver")
    assert signup(c2, "bob").status_code == 200
    mid = upload(c2, media_files / "portrait.jpg")      # same bytes as alice's: must NOT be treated as her duplicate
    drain(env)
    assert c2.get(f"/api/media/{alice['portrait']}/thumb").status_code == 404
    assert c2.get(f"/api/media/{alice['portrait']}/file").status_code == 404
    res = _search(c2, media_files)
    assert [x["id"] for x in res["results"]] == [mid]


def test_duplicate_upload_is_skipped(env, alice, media_files):
    c = env["client"]
    again = upload(c, media_files / "portrait.jpg", name="copy.jpg")
    drain(env)
    ids = [m["id"] for m in c.get("/api/media").json()["items"]]
    assert again not in ids                                           # hidden duplicate
    assert c.get("/api/stats").json()["photos"] == 3


def test_resume_after_interrupted_upload(env, alice, media_files):
    c = env["client"]
    data = (media_files / "clip.mp4").read_bytes()
    r = c.post("/api/uploads", json={"filename": "resume.mp4", "size": len(data)}).json()
    c.patch(f"/api/uploads/{r['id']}?offset=0", content=data[:100_000])
    st = c.get(f"/api/uploads/{r['id']}").json()
    assert st["offset"] == 100_000
    bad = c.patch(f"/api/uploads/{r['id']}?offset=5", content=b"x")
    assert bad.status_code == 409 and bad.json()["detail"]["offset"] == 100_000
    c.patch(f"/api/uploads/{r['id']}?offset=100000", content=data[100_000:])
    assert c.post(f"/api/uploads/{r['id']}/complete").status_code == 200


def test_export_zip(env, alice):
    import io
    import zipfile
    r = env["client"].post("/api/export", data={"ids": f"{alice['portrait']},{alice['coffee']}"})
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["coffee.jpg", "portrait.jpg"]
    assert z.testzip() is None


def test_two_people_in_the_query_any_vs_all(env, alice, media_files):
    import cv2
    img = cv2.imread(str(media_files / "portrait.jpg"))
    both = cv2.hconcat([img, cv2.flip(img, 1)])                       # two faces side by side
    ok, buf = cv2.imencode(".jpg", both)
    c = env["client"]
    d = c.post("/api/search/detect", files={"photo": ("two.jpg", buf.tobytes(), "image/jpeg")}).json()
    assert len(d["faces"]) == 2
    any_ = c.post("/api/search", json={"query_id": d["query_id"], "faces": [0, 1], "mode": "any"}).json()
    all_ = c.post("/api/search", json={"query_id": d["query_id"], "faces": [0, 1], "mode": "all"}).json()
    assert any_["total"] >= 3 and all_["total"] >= 3                     # same person twice: both modes find the portrait + videos
    one = c.post("/api/search", json={"query_id": d["query_id"], "faces": [0], "kind": "photo"}).json()
    assert all(r["kind"] == "photo" for r in one["results"])


def test_several_photos_of_one_person_and_rejecting_lookalikes(env, alice, media_files):
    c = env["client"]
    p = (media_files / "portrait.jpg").read_bytes()
    first = c.post("/api/search/detect", files={"photo": ("a.jpg", p, "image/jpeg")}).json()
    qid = first["query_id"]
    flipped = (media_files / "portrait_flipped.jpg").read_bytes()
    more = c.post("/api/search/detect", data={"query_id": qid}, files={"photo": ("b.jpg", flipped, "image/jpeg")}).json()
    assert more["query_id"] == qid and more["faces"][0]["i"] == 1 and more["faces"][0]["src"] == 1     # appended, numbered on
    same = c.post("/api/search", json={"query_id": qid, "faces": [0, 1], "mode": "same"}).json()
    assert same["total"] >= 3
    # "not this person": rejecting the best match hides it, and anything closer to it than to the query
    top = same["results"][0]
    r = c.post("/api/search/reject", json={"query_id": qid, "face_ids": [top["face_id"]]}).json()
    assert r["rejected"] == 1
    after = c.post("/api/search", json={"query_id": qid, "faces": [0, 1], "mode": "same"}).json()
    assert after["rejected"] == 1 and top["id"] not in [x["id"] for x in after["results"]]
    assert c.post("/api/search/reject", json={"query_id": qid, "clear": True}).json()["rejected"] == 0
    back = c.post("/api/search", json={"query_id": qid, "faces": [0, 1], "mode": "same"}).json()
    assert back["total"] == same["total"]


def test_reindex_rebuilds_all_faces(env, alice):
    from app import reindex
    c = env["client"]
    before = c.get("/api/stats").json()["faces"]
    reindex.main(["--yes"])
    assert c.get("/api/stats").json()["pending"] > 0
    drain(env)
    s = c.get("/api/stats").json()
    assert s["pending"] == 0 and s["faces"] == before and s["failed"] == 0


def test_large_and_small_faces_both_detected():
    import numpy as np
    from app import faces
    assert faces.analyze(np.zeros((50, 50, 3), np.uint8)) == []
    assert faces._iou((0, 0, 10, 10), (0, 0, 10, 10)) > 0.99
    assert faces._scales(1600, 4000)[0] == 1600 and len(faces._scales(1600, 4000)) >= 2
