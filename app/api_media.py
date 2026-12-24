"""Resumable uploads, library browsing, file serving, export, stats."""
import os
import queue
import re
import threading
import time
import uuid
import zipfile
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import config, db, jobs, security, storage
from .security import require_user

router = APIRouter(prefix="/api")
try:                      # advisory per-upload lock; not available on native Windows (single-process dev only)
    import fcntl
except ImportError:       # pragma: no cover
    fcntl = None

CHUNK = config.CHUNK_MB << 20
_SPACE_LOCK = 7_340_021


def _kind(name: str):
    ext = os.path.splitext(name)[1].lower()
    if ext in config.IMAGE_EXTS:
        return "photo", ext
    if ext in config.VIDEO_EXTS:
        return "video", ext
    return None, ext


def _clean_name(n: str) -> str:
    n = PurePosixPath(n.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f]", "", n)[:200] or "file"


def used_bytes(c, uid) -> int:
    a = c.execute("SELECT coalesce(sum(size),0) AS n FROM media WHERE user_id=%s AND status<>'duplicate'", (uid,)).fetchone()["n"]
    b = c.execute("SELECT coalesce(sum(size),0) AS n FROM uploads WHERE user_id=%s AND status='open'", (uid,)).fetchone()["n"]
    return int(a) + int(b)


_FULL = "The server is almost out of disk space."


def _pending_bytes(c) -> int:
    """Bytes that uploads active in the last hour (from anyone) have been promised but not written yet."""
    n, cutoff = 0, time.time() - 3600
    for r in c.execute("SELECT id, size FROM uploads WHERE status='open'").fetchall():
        try:
            st = storage.incoming(r["id"]).stat()
        except FileNotFoundError:
            continue
        if st.st_mtime > cutoff:
            n += max(0, r["size"] - st.st_size)
    return n


def _require_space(incoming: int):
    if storage.free_bytes() - incoming < config.MIN_FREE_GB << 30:
        raise HTTPException(507, _FULL)


# ------------------------------------------------------------------------ uploads
class NewUpload(BaseModel):
    filename: str = Field(max_length=500)
    size: int = Field(gt=0)
    rel_path: str = Field(default="", max_length=1000)


@router.post("/uploads")
def create_upload(body: NewUpload, u=Depends(require_user)):
    name = _clean_name(body.filename)
    kind, _ = _kind(name)
    if not kind:
        raise HTTPException(415, f"{name}: not a photo or video type FaceMatch can read.")
    if body.size > config.MAX_FILE_GB << 30:
        raise HTTPException(413, f"{name}: larger than the {config.MAX_FILE_GB} GB limit.")
    with db.conn() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(%s)", (_SPACE_LOCK,))   # simultaneous new uploads are counted one by one
        _require_space(body.size + _pending_bytes(c))
        quota = security.quota_for(u)
        if quota and used_bytes(c, u["id"]) + body.size > quota:
            raise HTTPException(413, "That would go over your storage limit.")
        uid = uuid.uuid4()
        c.execute("INSERT INTO uploads(id, user_id, filename, size, rel_path) VALUES (%s,%s,%s,%s,%s)",
                  (uid, u["id"], name, body.size, body.rel_path[:1000] or None))
        storage.incoming(uid).parent.mkdir(parents=True, exist_ok=True)
        storage.incoming(uid).touch()
    return {"id": str(uid), "offset": 0, "chunk_size": CHUNK}


def _upload(c, upload_id, uid):
    try:
        uuid.UUID(upload_id)
    except ValueError:
        raise HTTPException(404, "Unknown upload")
    row = c.execute("SELECT * FROM uploads WHERE id=%s AND user_id=%s", (upload_id, uid)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown upload")
    return row


@router.get("/uploads/{upload_id}")
def upload_status(upload_id: str, u=Depends(require_user)):
    with db.conn() as c:
        row = _upload(c, upload_id, u["id"])
    if row["status"] == "done":
        return {"id": upload_id, "offset": row["size"], "done": True, "media_id": row["media_id"]}
    p = storage.incoming(upload_id)
    return {"id": upload_id, "offset": p.stat().st_size if p.exists() else 0, "done": False, "chunk_size": CHUNK}


@router.patch("/uploads/{upload_id}")
async def upload_chunk(upload_id: str, offset: int, request: Request):
    u = await run_in_threadpool(security.require_user, request)
    with db.conn() as c:
        row = await run_in_threadpool(_upload, c, upload_id, u["id"])
    if row["status"] != "open":
        raise HTTPException(409, "Upload already finished")
    p = storage.incoming(upload_id)
    fd = os.open(p, os.O_RDWR | os.O_CREAT)
    try:
        if fcntl:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise HTTPException(409, "Another request is writing this upload")
        have = os.fstat(fd).st_size
        if offset != have:
            raise HTTPException(409, detail={"offset": have})
        os.lseek(fd, 0, os.SEEK_END)
        total = checked = have
        _require_space(min(CHUNK, row["size"] - have))
        async for chunk in request.stream():
            total += len(chunk)
            if total > row["size"]:
                os.ftruncate(fd, have)
                raise HTTPException(413, "More data than the file's declared size")
            if total - checked >= CHUNK:          # a long request must not outrun the check made at its start
                checked = total
                _require_space(CHUNK)
            os.write(fd, chunk)
        return {"offset": total}
    finally:
        os.close(fd)


@router.post("/uploads/{upload_id}/complete")
def upload_complete(upload_id: str, u=Depends(require_user)):
    with db.conn() as c:
        row = _upload(c, upload_id, u["id"])
        if row["status"] == "done":
            return {"media_id": row["media_id"]}
        src = storage.incoming(upload_id)
        have = src.stat().st_size if src.exists() else 0
        if have != row["size"]:
            raise HTTPException(409, detail={"offset": have})
        kind, ext = _kind(row["filename"])
        with c.transaction():
            m = c.execute(
                "INSERT INTO media(user_id, kind, name, rel_path, path, size) VALUES (%s,%s,%s,%s,'',%s) RETURNING id",
                (u["id"], kind, row["filename"], row["rel_path"], row["size"])).fetchone()
            rel = storage.media_rel(u["id"], m["id"], ext)
            dst = storage.abspath(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)
            c.execute("UPDATE media SET path=%s WHERE id=%s", (rel, m["id"]))
            c.execute("UPDATE uploads SET status='done', media_id=%s WHERE id=%s", (m["id"], upload_id))
            jobs.enqueue(c, "photo" if kind == "photo" else "video_probe", m["id"], priority=3 if kind == "photo" else 5)
    return {"media_id": m["id"]}


@router.delete("/uploads/{upload_id}")
def upload_cancel(upload_id: str, u=Depends(require_user)):
    with db.conn() as c:
        row = _upload(c, upload_id, u["id"])
        if row["status"] == "open":
            c.execute("DELETE FROM uploads WHERE id=%s", (upload_id,))
            try:
                storage.incoming(upload_id).unlink()
            except FileNotFoundError:
                pass
    return {"ok": True}


# ------------------------------------------------------------------------ library
def _item(r):
    return {"id": r["id"], "kind": r["kind"], "name": r["name"], "rel_path": r["rel_path"], "size": r["size"],
            "status": r["status"], "error": r["error"], "faces": r["faces"], "duration": r["duration_s"],
            "w": r["width"], "h": r["height"], "thumb": r["has_thumb"], "proxy": r["has_proxy"],
            "taken_at": r["taken_at"].isoformat() if r["taken_at"] else None,
            "created_at": r["created_at"].isoformat(),
            "progress": (r["segs_done"] / r["segs_total"]) if r["segs_total"] else None}


@router.get("/media")
def list_media(kind: str = "", status: str = "", q: str = "", before: int = 0, limit: int = 60, u=Depends(require_user)):
    limit = max(1, min(limit, 200))
    where, args = ["user_id=%s", "status<>'duplicate'"], [u["id"]]
    if kind in ("photo", "video"):
        where.append("kind=%s"); args.append(kind)
    if status in ("queued", "processing", "done", "failed"):
        where.append("status=%s"); args.append(status)
    if q:
        where.append("name ILIKE %s"); args.append("%" + q.replace("%", "").replace("_", r"\_") + "%")
    if before:
        where.append("id<%s"); args.append(before)
    with db.conn() as c:
        rows = c.execute(f"SELECT * FROM media WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT %s", (*args, limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [_item(r) for r in rows], "next": rows[-1]["id"] if more else None}


def _owned(c, mid, uid):
    row = c.execute("SELECT * FROM media WHERE id=%s AND user_id=%s", (mid, uid)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.get("/media/{mid}")
def media_one(mid: int, u=Depends(require_user)):
    with db.conn() as c:
        return _item(_owned(c, mid, u["id"]))


_PRIV = {"Cache-Control": "private, max-age=3600"}


@router.get("/media/{mid}/thumb")
def media_thumb(mid: int, u=Depends(require_user)):
    with db.conn() as c:
        _owned(c, mid, u["id"])
    p = storage.thumb_path(mid)
    if not p.exists():
        raise HTTPException(404, "No thumbnail yet")
    return FileResponse(p, media_type="image/jpeg", headers=_PRIV)


@router.get("/media/{mid}/file")
def media_file(mid: int, download: int = 0, u=Depends(require_user)):
    """Original file. FileResponse supports HTTP Range, so videos seek and big files resume."""
    with db.conn() as c:
        m = _owned(c, mid, u["id"])
    p = storage.abspath(m["path"])
    if not p.exists():
        raise HTTPException(404, "File missing")
    return FileResponse(p, filename=m["name"] if download else None, content_disposition_type="attachment" if download else "inline")


_WEB_IMG = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


@router.get("/media/{mid}/view")
def media_view(mid: int, u=Depends(require_user)):
    """A photo the browser can show: the original when possible, otherwise a cached JPEG (HEIC, TIFF, ...)."""
    with db.conn() as c:
        m = _owned(c, mid, u["id"])
    if m["kind"] != "photo":
        raise HTTPException(400, "Not a photo")
    p = storage.abspath(m["path"])
    if os.path.splitext(p.name)[1].lower() in _WEB_IMG:
        return FileResponse(p, headers=_PRIV)
    v = storage.root() / "view" / storage.shard(mid) / f"{mid}.jpg"
    if not v.exists():
        import cv2
        from . import faces as F
        img, _ = F.load_image(p)
        s = min(1.0, 2400 / max(img.shape[:2]))
        if s < 1:
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
        storage.write_atomic(v, buf.tobytes())
    return FileResponse(v, media_type="image/jpeg", headers=_PRIV)


@router.get("/media/{mid}/play")
def media_play(mid: int, u=Depends(require_user)):
    """The browser-playable version of a video (the original when it already plays)."""
    with db.conn() as c:
        m = _owned(c, mid, u["id"])
    p = storage.proxy_path(mid) if m["has_proxy"] else storage.abspath(m["path"])
    if not p.exists():
        raise HTTPException(404, "File missing")
    return FileResponse(p, media_type="video/mp4" if m["has_proxy"] else None)


@router.get("/faces/{fid}/crop")
def face_crop(fid: int, u=Depends(require_user)):
    with db.conn() as c:
        r = c.execute("SELECT fc.jpg FROM face_crops fc JOIN faces f ON f.id=fc.face_id WHERE fc.face_id=%s AND f.user_id=%s",
                      (fid, u["id"])).fetchone()
    if not r:
        raise HTTPException(404, "Not found")
    return Response(bytes(r["jpg"]), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class Ids(BaseModel):
    ids: list[int] = Field(max_length=5000)


@router.post("/media/delete")
def media_delete(body: Ids, u=Depends(require_user)):
    with db.conn() as c:
        rows = c.execute("DELETE FROM media WHERE user_id=%s AND id = ANY(%s) RETURNING id, path", (u["id"], body.ids)).fetchall()
    for r in rows:
        storage.remove_media_files(r["id"], r["path"])
    return {"deleted": len(rows)}


@router.post("/media/retry")
def media_retry(body: Ids, u=Depends(require_user)):
    n = 0
    with db.conn() as c:
        for m in c.execute("SELECT * FROM media WHERE user_id=%s AND id = ANY(%s) AND status='failed'", (u["id"], body.ids)).fetchall():
            with c.transaction():
                c.execute("DELETE FROM jobs WHERE media_id=%s", (m["id"],))
                c.execute("UPDATE media SET status='queued', error=NULL, segs_done=0 WHERE id=%s", (m["id"],))
                jobs.enqueue(c, "photo" if m["kind"] == "photo" else "video_probe", m["id"])
            n += 1
    return {"retried": n}


@router.get("/stats")
def stats(u=Depends(require_user)):
    with db.conn() as c:
        rows = c.execute("SELECT kind, status, count(*) AS n, coalesce(sum(size),0) AS bytes, coalesce(sum(faces),0) AS faces "
                         "FROM media WHERE user_id=%s GROUP BY kind, status", (u["id"],)).fetchall()
        q = c.execute("SELECT count(*) FILTER (WHERE j.status='queued') AS queued, count(*) FILTER (WHERE j.status='running') AS running "
                      "FROM jobs j JOIN media m ON m.id=j.media_id WHERE m.user_id=%s AND j.status IN ('queued','running')",
                      (u["id"],)).fetchone()
        used = used_bytes(c, u["id"])
    out = {"photos": 0, "videos": 0, "done": 0, "pending": 0, "failed": 0, "faces": 0, "bytes": used,
           "quota": security.quota_for(u), "queued": q["queued"], "running": q["running"]}
    for r in rows:
        if r["status"] == "duplicate":
            continue
        out["photos" if r["kind"] == "photo" else "videos"] += r["n"]
        out["faces"] += r["faces"]
        if r["status"] == "done":
            out["done"] += r["n"]
        elif r["status"] == "failed":
            out["failed"] += r["n"]
        else:
            out["pending"] += r["n"]
    return out


# ------------------------------------------------------------------------ export (streamed zip, constant memory)
class _Pipe:
    def __init__(self):
        self.q = queue.Queue(maxsize=8)
        self.pos = 0
        self.dead = threading.Event()      # set when the client went away

    def write(self, b):
        while not self.dead.is_set():
            try:
                self.q.put(bytes(b), timeout=1)
                break
            except queue.Full:
                continue
        else:
            raise BrokenPipeError("client disconnected")
        self.pos += len(b)
        return len(b)

    def flush(self):
        pass

    def tell(self):
        return self.pos


@router.post("/export")
def export_zip(ids: str = Form(...), u=Depends(require_user)):
    try:
        want = [int(x) for x in ids.split(",") if x][:5000]
    except ValueError:
        raise HTTPException(400, "bad ids")
    with db.conn() as c:
        rows = c.execute("SELECT id, name, path FROM media WHERE user_id=%s AND id = ANY(%s) ORDER BY id", (u["id"], want)).fetchall()
    if not rows:
        raise HTTPException(404, "Nothing to export")
    pipe = _Pipe()
    END = object()

    def produce():
        try:
            with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
                seen = set()
                for r in rows:
                    p = storage.abspath(r["path"])
                    if not p.exists():
                        continue
                    nm, i = r["name"], 1
                    while nm in seen:
                        i += 1
                        stem, ext = os.path.splitext(r["name"])
                        nm = f"{stem} ({i}){ext}"
                    seen.add(nm)
                    with z.open(zipfile.ZipInfo(nm, (2000, 1, 1, 0, 0, 0)), "w", force_zip64=True) as dst, open(p, "rb") as src:
                        while True:
                            b = src.read(1 << 20)
                            if not b:
                                break
                            dst.write(b)
        except BrokenPipeError:
            return
        finally:
            try:
                pipe.q.put(END, timeout=1)
            except queue.Full:
                pass

    threading.Thread(target=produce, daemon=True).start()

    def gen():
        try:
            while True:
                b = pipe.q.get()
                if b is END:
                    return
                yield b
        finally:
            pipe.dead.set()

    return StreamingResponse(gen(), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="facematch-photos.zip"'})
