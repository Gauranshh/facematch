"""Search by face: detect faces in the query photo, then find them in photos and video timelines."""
import base64
import datetime as dt
import threading
import uuid

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from . import config, db, faces as F
from .security import require_user

router = APIRouter(prefix="/api/search")
_ml = threading.BoundedSemaphore(int(__import__("os").environ.get("FM_API_ML_SLOTS", "3")))   # cap CPU used by query detection
EXACT_LIMIT = int(__import__("os").environ.get("FM_EXACT_LIMIT", "2000000"))   # accounts up to this many faces get an exact scan
_iter_ok = {}


MAX_QUERY_FACES = 24


def _issues(f):
    """Why a search face is weak, in words the app can show. Weak faces are what make relatives look alike."""
    out = []
    if f.eye_px < config.MIN_EYE_PX:
        out.append("small")
    if abs(f.yaw) > config.MAX_YAW:
        out.append("turned")
    if f.sharp < config.MIN_SHARPNESS:
        out.append("blurry")
    return out


def _owned_query(c, qid, uid):
    try:
        q = uuid.UUID(qid)
    except (ValueError, TypeError):
        return None
    return c.execute("SELECT * FROM queries WHERE id=%s AND user_id=%s AND expires_at > now()", (q, uid)).fetchone()


@router.post("/detect")
def detect(photo: UploadFile = File(...), query_id: str = Form(""), u=Depends(require_user)):
    """Find the faces in a search photo. Send `query_id` again with another photo to add more pictures of the same
    person (their faces are appended; the response lists only the new faces, numbered after the existing ones)."""
    data = photo.file.read((30 << 20) + 1)
    if len(data) > 30 << 20:
        raise HTTPException(413, "Photo is larger than 30 MB.")
    try:
        img, _ = F.load_image(data)
    except Exception:
        raise HTTPException(415, "That file isn't a photo FaceMatch can open.")
    if not _ml.acquire(timeout=30):
        raise HTTPException(503, "Busy, try again in a moment.")
    try:
        found = F.analyze(img, min_face=32)
    finally:
        _ml.release()
    if not found:
        raise HTTPException(422, "No face found in that photo. Try one where the face is clear and facing the camera.")
    found.sort(key=lambda f: -f.w * f.h)
    with db.conn() as c:
        old = _owned_query(c, query_id, u["id"]) if query_id else None
        have = len(old["embs"]) // config.EMB_DIM if old else 0
        found = found[:max(0, min(12, MAX_QUERY_FACES - have))]
        if not found:
            raise HTTPException(422, "That's enough faces for one search. Remove some or start again.")
        src = (max(old["srcs"]) + 1) if old and old["srcs"] else 0
        flat = np.concatenate([f.emb for f in found]).astype(float).tolist()
        goods = [bool(f.good) for f in found]
        if old:
            c.execute("UPDATE queries SET embs = embs || %s::real[], srcs = srcs || %s::int[], goods = goods || %s::boolean[], "
                      "expires_at = %s WHERE id=%s",
                      (flat, [src] * len(found), goods, dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2), old["id"]))
            qid = old["id"]
        else:
            qid = uuid.uuid4()
            c.execute("INSERT INTO queries(id, user_id, embs, srcs, goods, expires_at) VALUES (%s,%s,%s,%s,%s,%s)",
                      (qid, u["id"], flat, [src] * len(found), goods, dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2)))
    return {"query_id": str(qid), "src": src, "faces": [
        {"i": have + k, "src": src, "x": f.x, "y": f.y, "w": f.w, "h": f.h, "score": round(f.score, 3),
         "small": min(f.w, f.h) < 80, "good": bool(f.good), "issues": _issues(f),
         "crop": "data:image/jpeg;base64," + base64.b64encode(f.crop).decode()} for k, f in enumerate(found)]}


class Q(BaseModel):
    query_id: str
    faces: list[int] = Field(default=[0], max_length=12)
    mode: str = "any"                 # same: these faces are one person | any: at least one of them | all: every one of them
    threshold: float = 0.0            # 0 = server default
    kind: str = "all"                 # all | photo | video
    sort: str = "match"               # match | date
    offset: int = 0
    limit: int = Field(default=120, le=500)


def _ann_setup(c):
    """Per-transaction knobs for approximate (HNSW) search on big libraries."""
    if "v" not in _iter_ok:
        _iter_ok["v"] = db.vector_version() >= (0, 8)
    if _iter_ok["v"]:
        c.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        c.execute("SET LOCAL hnsw.max_scan_tuples = 200000")
    c.execute("SET LOCAL hnsw.ef_search = 400")


def _hits(c, uid, emb, thr, n_faces, kind, negs=()):
    """All faces of this user closer than `thr`, nearest first.

    Up to EXACT_LIMIT faces per user the scan is exact (nothing can be missed; ~0.1 s per 300k faces).
    Beyond that it uses the HNSW index, which is approximate but stays fast at tens of millions of faces.
    `negs` are faces the user rejected: a face that is closer to any of them than to the query is dropped."""
    cap = 20000
    exact = n_faces <= EXACT_LIMIT
    dist = 1.0 - thr
    d = "((f.emb <=> %s) + 0)" if exact else "(f.emb <=> %s)"     # "+ 0" keeps the planner off the ANN index
    sql = ["SELECT f.id, f.media_id, f.ts_ms, f.t_start, f.t_end, 1 - (f.emb <=> %s) AS sim",
           "FROM faces f JOIN media m ON m.id = f.media_id", "WHERE f.user_id = %s"]
    args = [emb, uid]
    if kind != "all":
        sql.append("AND m.kind = %s")
        args.append(kind)
    # faces that failed the quality gate (blurry, tiny, turned away) must match more closely: they carry less detail,
    # and that missing detail is exactly what tells a person from their mother, father or sibling
    sql.append(f"AND {d} <= CASE WHEN coalesce(f.good, true) THEN %s ELSE %s END")
    args += [emb, dist, dist - config.LOWQ_EXTRA]
    for n in negs:     # a rejected face ("not this person") wins ties: keep only faces clearly closer to the query
        sql.append(f"AND (f.emb <=> %s) > {d} + %s")
        args += [n, emb, config.REJECT_MARGIN]
    sql.append(f"ORDER BY {d} LIMIT %s")
    args += [emb, cap]
    with c.transaction():
        if exact:
            c.execute("SET LOCAL max_parallel_workers_per_gather = 4")
            c.execute("SET LOCAL parallel_setup_cost = 0")
            c.execute("SET LOCAL parallel_tuple_cost = 0")
            c.execute("SET LOCAL min_parallel_table_scan_size = 0")
        else:
            _ann_setup(c)
        return c.execute("\n".join(sql), args).fetchall()


def _merge_spans(spans):
    """Join appearances that touch or nearly touch (a video is analysed in segments, so one stretch of screen time
    can arrive in pieces). Keeps the best-matching frame of each merged stretch."""
    gap = int(config.TRACK_GAP_S * 1000)
    out = []
    for s in sorted(spans, key=lambda s: s["start"] or 0):
        if out and s["start"] - out[-1]["end"] <= gap:
            o = out[-1]
            o["end"] = max(o["end"], s["end"])
            if s["sim"] > o["sim"]:
                o["sim"], o["at"], o["face_id"] = s["sim"], s["at"], s["face_id"]
        else:
            out.append(dict(s))
    return out


@router.post("")
def search(q: Q, u=Depends(require_user)):
    thr = q.threshold or config.MATCH_THRESHOLD
    thr = max(0.2, min(0.95, thr))
    with db.conn() as c:
        row = _owned_query(c, q.query_id, u["id"])
        if not row:
            raise HTTPException(404, "Search expired. Choose the photo again.")
        embs = np.array(row["embs"], dtype=np.float32).reshape(-1, config.EMB_DIM)
        picks = [i for i in q.faces if 0 <= i < len(embs)] or [0]
        n_faces = c.execute("SELECT coalesce(sum(faces),0) AS n FROM media WHERE user_id=%s", (u["id"],)).fetchone()["n"]
        negs = [r["emb"].to_numpy().astype(np.float32) for r in
                c.execute("SELECT emb FROM faces WHERE user_id=%s AND id = ANY(%s)", (u["id"], row["neg"][-40:])).fetchall()]
        goods = list(row.get("goods") or [])
        if any(i < len(goods) and not goods[i] for i in picks) and not (q.mode == "same" and len(picks) >= 3):
            thr = min(0.95, thr + config.LOWQ_EXTRA)   # a weak search photo needs a stricter bar (several photos of one person offset it)
        if q.mode == "same" and len(picks) > 1:
            # several pictures of ONE person: a face must be close to them *on average*. Mean similarity to the photos
            # equals |m| * cos(face, m) for the unnormalised mean m, so search around m's direction with threshold thr/|m|.
            # (Plain averaging of the vectors and reusing thr lets more look-alikes in; measured on LFW.)
            centre = embs[picks].mean(axis=0)
            norm = max(float(np.linalg.norm(centre)), 1e-9)
            queries = [(centre / norm, min(0.98, thr / norm))]
        else:
            queries = [(embs[i], thr) for i in picks]
        per = [_hits(c, u["id"], e, t, n_faces, q.kind, negs) for e, t in queries]

        # fold the per-face hits into one entry per photo / video
        by_media = []
        for hits in per:
            d = {}
            for h in hits:
                e = d.setdefault(h["media_id"], {"sim": 0.0, "face_id": None, "spans": {}})
                if h["sim"] > e["sim"]:
                    e["sim"], e["face_id"] = float(h["sim"]), h["id"]
                if h["ts_ms"] is not None:
                    key = (h["t_start"], h["t_end"])
                    cur = e["spans"].get(key)
                    if not cur or h["sim"] > cur["sim"]:
                        e["spans"][key] = {"start": h["t_start"], "end": h["t_end"], "at": h["ts_ms"],
                                           "sim": float(h["sim"]), "face_id": h["id"]}
            by_media.append(d)
        ids = set(by_media[0])
        for d in by_media[1:]:
            ids = (ids & set(d)) if q.mode == "all" else (ids | set(d))
        merged = {}
        for mid in ids:
            parts = [d[mid] for d in by_media if mid in d]
            spans = {}
            for p in parts:
                spans.update(p["spans"])
            best = max(parts, key=lambda p: p["sim"])
            merged[mid] = {"sim": best["sim"], "face_id": best["face_id"], "spans": list(spans.values())}
        total = len(merged)
        if not merged:
            return {"total": 0, "results": [], "threshold": thr, "rejected": len(row["neg"])}
        meta = {r["id"]: r for r in c.execute(
            "SELECT id, kind, name, rel_path, width, height, duration_s, taken_at, created_at, has_thumb FROM media WHERE id = ANY(%s)",
            (list(merged),)).fetchall()}
    order = sorted(merged, key=(lambda m: -merged[m]["sim"]) if q.sort == "match" else
                   (lambda m: -(meta[m]["taken_at"] or meta[m]["created_at"]).timestamp()))
    out = []
    for mid in order[q.offset:q.offset + q.limit]:
        m, r = meta[mid], merged[mid]
        item = {"id": mid, "kind": m["kind"], "name": m["name"], "rel_path": m["rel_path"], "sim": round(r["sim"], 3),
                "face_id": r["face_id"], "thumb": m["has_thumb"], "duration": m["duration_s"],
                "taken_at": (m["taken_at"] or m["created_at"]).isoformat()}
        if m["kind"] == "video":
            sp = _merge_spans(r["spans"])
            item["spans"] = [{"start": s["start"], "end": s["end"], "at": s["at"], "sim": round(s["sim"], 3), "face_id": s["face_id"]}
                             for s in sp][:60]
            item["spans_total"] = len(sp)
        out.append(item)
    return {"total": total, "results": out, "threshold": thr, "rejected": len(row["neg"])}


class Reject(BaseModel):
    query_id: str
    face_ids: list[int] = Field(default=[], max_length=500)
    clear: bool = False


@router.post("/reject")
def reject(body: Reject, u=Depends(require_user)):
    """'Not this person': the faces behind these results are remembered for this search. Anything that looks more like
    one of them than like the person you are looking for is hidden from then on."""
    with db.conn() as c:
        row = _owned_query(c, body.query_id, u["id"])
        if not row:
            raise HTTPException(404, "Search expired. Choose the photo again.")
        if body.clear:
            c.execute("UPDATE queries SET neg='{}' WHERE id=%s", (row["id"],))
            return {"rejected": 0}
        ok = [r["id"] for r in c.execute("SELECT id FROM faces WHERE user_id=%s AND id = ANY(%s)", (u["id"], body.face_ids)).fetchall()]
        neg = (list(row["neg"]) + [i for i in ok if i not in row["neg"]])[-40:]
        c.execute("UPDATE queries SET neg=%s WHERE id=%s", (neg, row["id"]))
        return {"rejected": len(neg)}
