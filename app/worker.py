"""Background workers: turn uploaded files into searchable faces.

Run one worker process per CPU core you want to dedicate to indexing:
    python -m app.worker --procs 4
Workers coordinate through the database queue, so you can also start them on other machines
(sharing the same data volume).
"""
import argparse
import datetime as dt
import hashlib
import logging
import multiprocessing as mp
import os
import signal
import time
import traceback

import cv2
import numpy as np
import psycopg

from . import config, db, faces as F, jobs, storage, video

log = logging.getLogger("facematch.worker")
STOP = False


# --------------------------------------------------------------------------- helpers
def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb", buffering=0) as f:
        while True:
            b = f.read(4 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _insert_face(c, uid, media_id, f, ts=None, t0=None, t1=None):
    fid = c.execute(
        """INSERT INTO faces(user_id, media_id, ts_ms, t_start, t_end, x, y, w, h, score, emb, eye_px, yaw, sharp, good)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (uid, media_id, ts, t0, t1, f.x, f.y, f.w, f.h, f.score, f.emb, f.eye_px, f.yaw, f.sharp, f.good)).fetchone()["id"]
    if f.crop:
        c.execute("INSERT INTO face_crops(face_id, jpg) VALUES (%s,%s)", (fid, f.crop))
    return fid


def _mark_duplicate(c, m, sha) -> bool:
    dup = c.execute("SELECT id FROM media WHERE user_id=%s AND sha256=%s AND id<>%s AND status IN ('done','processing','queued') "
                    "ORDER BY id LIMIT 1", (m["user_id"], sha, m["id"])).fetchone()
    if not dup:
        return False
    c.execute("UPDATE media SET status='duplicate', sha256=%s, error=%s WHERE id=%s",
              (sha, f"same file as #{dup['id']}", m["id"]))
    storage.remove_media_files(m["id"], m["path"])
    c.execute("DELETE FROM jobs WHERE media_id=%s AND status<>'running'", (m["id"],))
    return True


# --------------------------------------------------------------------------- photo
def do_photo(c, job, m):
    path = storage.abspath(m["path"])
    sha = _sha256(path)
    if _mark_duplicate(c, m, sha):
        return
    c.execute("UPDATE media SET status='processing', sha256=%s WHERE id=%s", (sha, m["id"]))
    img, taken, (W, H) = F.load_image_ex(path)
    found = F.analyze(img)
    s = 480 / max(H, W)
    th = cv2.resize(img, (max(1, int(W * s)), max(1, int(H * s))), interpolation=cv2.INTER_AREA) if s < 1 else img
    ok, buf = cv2.imencode(".jpg", th, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if ok:
        storage.write_atomic(storage.thumb_path(m["id"]), buf.tobytes())
    taken_at = None
    if taken:
        try:
            taken_at = dt.datetime.strptime(str(taken)[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    with c.transaction():
        c.execute("DELETE FROM faces WHERE media_id=%s", (m["id"],))
        for f in found:
            _insert_face(c, m["user_id"], m["id"], f)
        c.execute("UPDATE media SET status='done', width=%s, height=%s, faces=%s, has_thumb=%s, taken_at=%s, error=NULL "
                  "WHERE id=%s", (W, H, len(found), bool(ok), taken_at, m["id"]))
        jobs.done(c, job["id"])


# --------------------------------------------------------------------------- video
def do_video_probe(c, job, m):
    path = storage.abspath(m["path"])
    sha = _sha256(path)
    if _mark_duplicate(c, m, sha):
        return
    c.execute("UPDATE media SET status='processing', sha256=%s WHERE id=%s", (sha, m["id"]))
    info = video.probe(path)
    dur = info["duration"]
    if dur <= 0:
        raise video.VideoError("video has no duration")
    jpg = video.thumbnail(path, min(dur * 0.1, 5))
    if jpg:
        storage.write_atomic(storage.thumb_path(m["id"]), jpg)
    segs = max(1, int(np.ceil(dur / config.VIDEO_SEGMENT_S)))
    taken = None
    if info.get("created"):
        try:
            taken = dt.datetime.fromisoformat(info["created"].replace("Z", "+00:00"))
        except ValueError:
            pass
    need_proxy = config.VIDEO_PROXY and not video.playable_in_browser(info)
    with c.transaction():
        c.execute("DELETE FROM faces WHERE media_id=%s", (m["id"],))
        c.execute("DELETE FROM jobs WHERE media_id=%s AND kind IN ('video_segment','video_proxy')", (m["id"],))
        c.execute("UPDATE media SET width=%s, height=%s, duration_s=%s, taken_at=%s, has_thumb=%s, segs_total=%s, "
                  "segs_done=0, faces=0 WHERE id=%s", (info["width"], info["height"], dur, taken, bool(jpg), segs, m["id"]))
        for i in range(segs):
            jobs.enqueue(c, "video_segment", m["id"], priority=4, arg_start=i * config.VIDEO_SEGMENT_S,
                         arg_len=min(config.VIDEO_SEGMENT_S, dur - i * config.VIDEO_SEGMENT_S) + 0.001)
        if need_proxy:
            jobs.enqueue(c, "video_proxy", m["id"], priority=8)
        jobs.done(c, job["id"])


class _Track:
    __slots__ = ("mean", "n", "start", "last", "samples")

    def __init__(self, f, ts):
        self.mean, self.n, self.start, self.last = f.emb.copy(), 1, ts, ts
        self.samples = [(ts, f)]

    @staticmethod
    def quality(f):
        return f.score * min(f.w, f.h) * (1.0 if f.good else 0.3) * min(1.0, f.sharp / 200.0 + 0.5)

    def add(self, f, ts):
        self.mean = self.mean * self.n + f.emb
        self.n += 1
        self.mean /= max(float(np.linalg.norm(self.mean)), 1e-9)
        self.last = ts
        last_kept = self.samples[-1][0]
        diverse = max(float(np.dot(f.emb, s.emb)) for _, s in self.samples) < 0.88
        if len(self.samples) < 6 and (diverse or ts - last_kept >= 5000):
            self.samples.append((ts, f))
        else:
            worst = min(range(len(self.samples)), key=lambda i: self.quality(self.samples[i][1]))
            if self.quality(f) > 1.3 * self.quality(self.samples[worst][1]):
                self.samples[worst] = (ts, f)


def do_video_segment(c, job, m):
    path = storage.abspath(m["path"])
    info = video.probe(path)
    a_ms, b_ms = int(job["arg_start"] * 1000), int((job["arg_start"] + job["arg_len"]) * 1000)
    gap = int(config.TRACK_GAP_S * 1000)
    frame_ms = int(1000 / config.VIDEO_FPS)     # a sample stands for the interval that follows it
    open_tracks, closed = [], []
    with c.transaction():   # retry-safe: clear whatever an earlier attempt of this segment stored
        c.execute("DELETE FROM faces WHERE media_id=%s AND ts_ms >= %s AND ts_ms < %s", (m["id"], a_ms, b_ms))
    n = 0
    for ts, frame in video.frames(path, info, job["arg_start"], job["arg_len"]):
        n += 1
        found = F.analyze(frame, max_side=max(frame.shape[:2]), min_face=config.VIDEO_MIN_FACE_PX, want_crops=True)
        still = []
        for t in open_tracks:
            (closed if ts - t.last > gap else still).append(t)
        open_tracks = still
        taken = set()
        for f in sorted(found, key=lambda f: -f.w * f.h):
            best, bs = None, config.TRACK_SIM
            for i, t in enumerate(open_tracks):
                if i in taken:
                    continue
                s = float(np.dot(f.emb, t.mean))
                if s > bs:
                    best, bs = i, s
            if best is None:
                open_tracks.append(_Track(f, ts))
                taken.add(len(open_tracks) - 1)
            else:
                open_tracks[best].add(f, ts)
                taken.add(best)
        if n % 30 == 0 and not jobs.heartbeat(c, job["id"]):
            log.info("job %s cancelled (media deleted)", job["id"])
            return
        if STOP:
            raise InterruptedError("worker stopping")
    closed.extend(open_tracks)
    # frame geometry is in downscaled video pixels; keep it, the UI only needs the crop thumbnail
    with c.transaction():
        for t in closed:
            for ts, f in t.samples:
                _insert_face(c, m["user_id"], m["id"], f, ts=ts, t0=t.start, t1=t.last + frame_ms)
        row = c.execute("UPDATE media SET segs_done=segs_done+1 WHERE id=%s RETURNING segs_done, segs_total", (m["id"],)).fetchone()
        if row and row["segs_done"] >= row["segs_total"]:
            cnt = c.execute("SELECT count(*) AS n FROM faces WHERE media_id=%s", (m["id"],)).fetchone()["n"]
            c.execute("UPDATE media SET status='done', faces=%s, error=NULL WHERE id=%s", (cnt, m["id"]))
        jobs.done(c, job["id"])


def do_video_proxy(c, job, m):
    dst = storage.proxy_path(m["id"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    video.make_proxy(storage.abspath(m["path"]), dst)
    with c.transaction():
        c.execute("UPDATE media SET has_proxy=true WHERE id=%s", (m["id"],))
        jobs.done(c, job["id"])


HANDLERS = {"photo": do_photo, "video_probe": do_video_probe, "video_segment": do_video_segment, "video_proxy": do_video_proxy}


# --------------------------------------------------------------------------- loop
from PIL import Image, UnidentifiedImageError   # noqa: E402

PERMANENT = (video.VideoError, UnidentifiedImageError, Image.DecompressionBombError, ValueError)


def _friendly(e):
    if isinstance(e, UnidentifiedImageError):
        return "This file is not a readable image."
    if isinstance(e, video.VideoError):
        return "This video could not be read (it may be corrupted or in an unsupported format)."
    return f"{type(e).__name__}: {e}"


def run_job(c, job):
    m = c.execute("SELECT * FROM media WHERE id=%s", (job["media_id"],)).fetchone()
    if not m:
        c.execute("DELETE FROM jobs WHERE id=%s", (job["id"],))
        return
    try:
        HANDLERS[job["kind"]](c, job, m)
    except InterruptedError:
        jobs.fail(c, {**job, "attempts": 0}, "worker stopped")
    except Exception as e:
        log.warning("job %s (%s #%s) failed: %s", job["id"], job["kind"], job["media_id"], e)
        log.debug(traceback.format_exc())
        if isinstance(e, PERMANENT):       # a corrupt file will not get better on retry (and re-reading 50 GB is costly)
            job = {**job, "attempts": config.JOB_MAX_ATTEMPTS}
        final = jobs.fail(c, job, _friendly(e))
        if final and job["kind"] != "video_proxy":
            c.execute("UPDATE media SET status='failed', error=%s WHERE id=%s", (_friendly(e)[:300], job["media_id"]))


def loop(idle_exit=False):
    cv2.setNumThreads(int(os.environ.get("FM_CV_THREADS", "1")))
    storage.ensure_dirs()
    while not STOP:
        try:
            if _loop(idle_exit):
                return
        except psycopg.OperationalError as e:      # database restarted / network blip: wait and reconnect
            log.warning("database unavailable (%s); retrying in 5 s", str(e)[:80])
            time.sleep(5)


def _loop(idle_exit):
    last_sweep = 0
    with db.conn() as c:
        while not STOP:
            now = time.time()
            if now - last_sweep > 60:
                last_sweep = now
                try:
                    n = jobs.requeue_stale(c)
                    if n:
                        log.info("re-queued %d stale jobs", n)
                    storage.sweep_incoming(config.UPLOAD_TTL_H)
                    c.execute("DELETE FROM sessions WHERE expires_at < now()")
                    c.execute("DELETE FROM queries WHERE expires_at < now()")
                    c.execute("DELETE FROM rate_events WHERE at < now() - interval '1 day'")
                    c.execute("DELETE FROM uploads WHERE status='open' AND created_at < now() - (%s * interval '1 hour')",
                              (config.UPLOAD_TTL_H,))
                except psycopg.OperationalError:
                    raise
                except Exception:
                    log.exception("housekeeping failed")
            job = jobs.claim(c, config.WORKER_ID)
            if not job:
                if idle_exit:
                    return True
                time.sleep(config.POLL_S)
                continue
            run_job(c, job)
    return True


def _child(i):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _install()
    logging.basicConfig(level=logging.INFO, format=f"%(asctime)s w{i} %(levelname)s %(message)s")
    loop()


def _install():
    def stop(*_):
        global STOP
        STOP = True
    signal.signal(signal.SIGTERM, stop)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", type=int, default=int(os.environ.get("FM_WORKERS", "1")))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from . import models
    models.ensure()
    db.init_schema()
    if a.procs <= 1:
        _install()
        loop()
        return
    ps = [mp.get_context("spawn").Process(target=_child, args=(i,), daemon=False) for i in range(a.procs)]
    for p in ps:
        p.start()
    try:
        while any(p.is_alive() for p in ps):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in ps:
            if p.is_alive():
                p.terminate()
        for p in ps:
            p.join(30)


if __name__ == "__main__":
    main()
