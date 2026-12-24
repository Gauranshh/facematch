from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import config, db
from .api_auth import purge_user, signup_open
from .security import require_admin

router = APIRouter(prefix="/api/admin")


@router.get("/overview")
def overview(u=Depends(require_admin)):
    with db.conn() as c:
        users = c.execute(
            """SELECT u.id, u.username, u.role, u.quota_bytes, u.created_at,
                      count(m.id) FILTER (WHERE m.status<>'duplicate') AS items,
                      coalesce(sum(m.size) FILTER (WHERE m.status<>'duplicate'),0) AS bytes
               FROM users u LEFT JOIN media m ON m.user_id=u.id GROUP BY u.id ORDER BY u.id""").fetchall()
        q = c.execute("SELECT status, count(*) AS n FROM jobs GROUP BY status").fetchall()
        workers = c.execute("SELECT count(DISTINCT worker) AS n FROM jobs WHERE status='running'").fetchone()["n"]
        faces = c.execute("SELECT count(*) AS n FROM faces").fetchone()["n"]
        sg = signup_open(c)
    return {"users": [{**r, "created_at": r["created_at"].isoformat(), "bytes": int(r["bytes"])} for r in users],
            "jobs": {r["status"]: r["n"] for r in q}, "active_workers": workers, "faces": faces, "signup": sg,
            "default_quota_gb": config.QUOTA_GB, "recognizer": config.RECOGNIZER}


class Signup(BaseModel):
    open: bool


@router.post("/signup")
def set_signup(body: Signup, u=Depends(require_admin)):
    with db.conn() as c:
        c.execute("INSERT INTO settings(key,value) VALUES ('signup',%s) ON CONFLICT (key) DO UPDATE SET value=excluded.value",
                  ("1" if body.open else "0",))
    return {"ok": True}


class Quota(BaseModel):
    gb: float | None = None       # null = server default, 0 = unlimited


@router.post("/users/{uid}/quota")
def set_quota(uid: int, body: Quota, u=Depends(require_admin)):
    with db.conn() as c:
        c.execute("UPDATE users SET quota_bytes=%s WHERE id=%s", (None if body.gb is None else int(body.gb * (1 << 30)), uid))
    return {"ok": True}


@router.delete("/users/{uid}")
def delete_user(uid: int, u=Depends(require_admin)):
    if uid == u["id"]:
        raise HTTPException(400, "Use 'Delete my account' for your own account.")
    with db.conn() as c:
        purge_user(c, uid)
    return {"ok": True}


@router.post("/jobs/retry-failed")
def retry_failed(u=Depends(require_admin)):
    with db.conn() as c:
        n = c.execute("UPDATE jobs SET status='queued', attempts=0, run_after=now(), error=NULL WHERE status='failed'").rowcount
        c.execute("UPDATE media SET status='queued', error=NULL WHERE status='failed'")
    return {"retried": n}
