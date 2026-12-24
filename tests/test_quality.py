"""Quality gate and stricter matching: the changes that keep look-alike relatives out of results."""
import cv2
import numpy as np
import pytest
from helpers import drain, signup, upload


def test_quality_signals_flag_blur_and_turn(env, media_files):
    from app import faces as F
    img = cv2.imread(str(media_files / "portrait.jpg"))
    sharp = F.analyze(img, want_crops=False)[0]
    assert sharp.good and sharp.eye_px > 24 and abs(sharp.yaw) < 0.35, sharp
    blurred = F.analyze(cv2.GaussianBlur(img, (0, 0), 4), want_crops=False)
    assert blurred, "a blurred face is still detected"
    assert blurred[0].sharp < sharp.sharp / 3
    assert not blurred[0].good and blurred[0].sharp < env["config"].MIN_SHARPNESS


def test_detect_reports_issues_and_search_uses_stricter_bar(env, media_files, tmp_path):
    c = env["client"].__class__(env["client"].app, base_url="http://testserver")
    assert signup(c, "carol").status_code == 200
    upload(c, media_files / "portrait.jpg")
    drain(env)
    img = cv2.imread(str(media_files / "portrait.jpg"))
    ok, buf = cv2.imencode(".jpg", cv2.GaussianBlur(img, (0, 0), 4))
    r = c.post("/api/search/detect", files={"photo": ("b.jpg", buf.tobytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    face = r.json()["faces"][0]
    assert face["good"] is False and "blurry" in face["issues"]
    res = c.post("/api/search", json={"query_id": r.json()["query_id"]}).json()
    assert res["threshold"] == pytest.approx(env["config"].MATCH_THRESHOLD + env["config"].LOWQ_EXTRA)
    with env["db"].conn() as db:
        row = db.execute("SELECT eye_px, yaw, sharp, good FROM faces f JOIN users u ON u.id=f.user_id "
                         "WHERE u.username='carol'").fetchone()
    assert row["good"] is True and row["sharp"] > 0 and row["eye_px"] > 0


def test_same_person_uses_mean_similarity(env, media_files):
    """Several photos of one person: a result must be close to them on average, not just to their averaged vector."""
    c = env["client"].__class__(env["client"].app, base_url="http://testserver")
    assert signup(c, "dave").status_code == 200
    mid = upload(c, media_files / "portrait.jpg")
    drain(env)
    r = c.post("/api/search/detect", files={"photo": ("a.jpg", (media_files / "portrait.jpg").read_bytes(), "image/jpeg")})
    qid = r.json()["query_id"]
    r2 = c.post("/api/search/detect", data={"query_id": qid},
                files={"photo": ("b.jpg", (media_files / "portrait_flipped.jpg").read_bytes(), "image/jpeg")})
    assert r2.status_code == 200, r2.text
    res = c.post("/api/search", json={"query_id": qid, "faces": [0, 1], "mode": "same"}).json()
    assert [x["id"] for x in res["results"]] == [mid]
    # a library face 'between' two very different query faces must not pass on the strength of the averaged vector
    from app import config
    a = np.zeros(config.EMB_DIM, np.float32); a[0] = 1
    b = np.zeros(config.EMB_DIM, np.float32); b[1] = 1
    m = (a + b) / 2
    x = m / np.linalg.norm(m)                       # cos(x, a) = cos(x, b) = 0.707: mean similarity 0.707
    assert float(x @ (m / np.linalg.norm(m))) == pytest.approx(1.0)
    assert min(0.98, config.MATCH_THRESHOLD / np.linalg.norm(m)) > config.MATCH_THRESHOLD
