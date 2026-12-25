import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import config, db, security, storage
from .security import require_user

router = APIRouter(prefix="/api")
THEMES = {"dusk", "paper", "mint", "ember", "ocean", "mono"}
NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")


def signup_open(c) -> bool:
    row = c.execute("SELECT value FROM settings WHERE key='signup'").fetchone()
    return (row["value"] == "1") if row else config.SIGNUP_OPEN


def public_user(u):
    return {"id": u["id"], "username": u["username"], "role": u["role"], "theme": u["theme"]}


@router.get("/auth/state")
def state(request: Request):
    u = security.user_from_request(request)
    with db.conn() as c:
        owner = security.open_owner(c)
        no_pw = c.execute("SELECT username FROM users WHERE pw_hash=%s", (security.NO_PASSWORD,)).fetchone()
        n = c.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        return {"user": public_user(u) if u else None, "needs_setup": n == 0, "signup_open": signup_open(c) or n == 0,
                "setup_code_required": bool(config.SETUP_CODE) and n == 0,
                "login": owner is None,                 # false = this PC only, nobody signs in
                "has_password": no_pw is None,          # false = the local owner still has to choose one
                "match_threshold": config.MATCH_THRESHOLD}


class Cred(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=200)
    consent: bool = False
    setup_code: str = ""


@router.post("/auth/signup")
def signup(body: Cred, request: Request, response: Response):
    if not NAME_RE.match(body.username):
        raise HTTPException(400, "Username: 3-32 letters, numbers, dot, dash or underscore.")
    if not body.consent:
        raise HTTPException(400, "Please accept the privacy terms to create an account.")
    ip = security.client_ip(request)
    with db.conn() as c:
        if security.open_owner(c):
            raise HTTPException(403, "This FaceMatch has no login. Set a password in Account first.")
        security.throttle(c, f"signup:{ip}", config.SIGNUP_PER_HOUR, 3600)
        security.hit(c, f"signup:{ip}")
        with c.transaction():
            c.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
            n = c.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
            first = n == 0
            if first and config.SETUP_CODE and body.setup_code != config.SETUP_CODE:
                raise HTTPException(403, "Setup code is wrong. Use the FM_SETUP_CODE value from your .env file.")
            if not first and not signup_open(c):
                raise HTTPException(403, "Sign-up is closed. Ask the admin for an account.")
            try:
                row = c.execute("INSERT INTO users(username, pw_hash, role) VALUES (%s,%s,%s) RETURNING id",
                                (body.username, security.hash_password(body.password), "admin" if first else "member")).fetchone()
            except Exception as e:  # unique violation
                if "users_username_ci" in str(e):
                    raise HTTPException(409, "That username is taken.")
                raise
        tok = security.new_session(c, row["id"])
    security.set_cookie(response, tok)
    return {"ok": True}


class Login(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response):
    ip = security.client_ip(request)
    uname = body.username.strip().lower()[:64]
    with db.conn() as c:
        security.throttle(c, f"login:{ip}", 20, 600)
        security.throttle(c, f"login:u:{uname}", 8, 600)
        u = c.execute("SELECT * FROM users WHERE lower(username)=%s", (uname,)).fetchone()
        ok = security.verify_password(body.password, u["pw_hash"] if u else security._DUMMY) and u is not None
        if not ok:
            security.hit(c, f"login:{ip}")
            security.hit(c, f"login:u:{uname}")
            raise HTTPException(401, "Wrong username or password.")
        tok = security.new_session(c, u["id"])
    security.set_cookie(response, tok)
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    tok = request.cookies.get(security.COOKIE)
    if tok:
        with db.conn() as c:
            security.drop_session(c, tok)
    response.delete_cookie(security.COOKIE, path="/")
    return {"ok": True}


class Theme(BaseModel):
    theme: str


@router.post("/me/theme")
def set_theme(body: Theme, u=Depends(require_user)):
    if body.theme not in THEMES:
        raise HTTPException(400, "Unknown theme")
    with db.conn() as c:
        c.execute("UPDATE users SET theme=%s WHERE id=%s", (body.theme, u["id"]))
    return {"ok": True}


class Pw(BaseModel):
    old: str
    new: str = Field(min_length=8, max_length=200)


@router.post("/me/password")
def change_password(body: Pw, request: Request, u=Depends(require_user)):
    with db.conn() as c:
        row = c.execute("SELECT pw_hash FROM users WHERE id=%s", (u["id"],)).fetchone()
        if not security.verify_password(body.old, row["pw_hash"]):
            raise HTTPException(403, "Current password is wrong.")
        c.execute("UPDATE users SET pw_hash=%s WHERE id=%s", (security.hash_password(body.new), u["id"]))
        keep = request.cookies.get(security.COOKIE)
        c.execute("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s", (u["id"], security._th(keep)))
    return {"ok": True}


class FirstPw(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    new: str = Field(min_length=8, max_length=200)


@router.post("/me/first-password")
def first_password(body: FirstPw, response: Response, u=Depends(require_user)):
    """Give the local owner a name and password. From then on FaceMatch asks for them (unless FM_LOGIN=0)."""
    if not NAME_RE.match(body.username):
        raise HTTPException(400, "Username: 3-32 letters, numbers, dot, dash or underscore.")
    with db.conn() as c:
        n = c.execute("UPDATE users SET username=%s, pw_hash=%s WHERE id=%s AND pw_hash=%s",
                      (body.username, security.hash_password(body.new), u["id"], security.NO_PASSWORD)).rowcount
        if not n:
            raise HTTPException(409, "This account already has a password.")
        tok = security.new_session(c, u["id"])
    security.set_cookie(response, tok)
    return {"ok": True}


def purge_user(c, uid: int):
    """Remove an account and every file and face that belongs to it."""
    rows = c.execute("SELECT id, path FROM media WHERE user_id=%s", (uid,)).fetchall()
    c.execute("DELETE FROM users WHERE id=%s", (uid,))      # cascades to sessions, media, faces, jobs, uploads
    for r in rows:
        storage.remove_media_files(r["id"], r["path"])
    import shutil
    shutil.rmtree(storage.root() / "media" / str(uid), ignore_errors=True)


class DeleteMe(BaseModel):
    password: str


@router.post("/me/delete")
def delete_me(body: DeleteMe, response: Response, u=Depends(require_user)):
    with db.conn() as c:
        row = c.execute("SELECT pw_hash FROM users WHERE id=%s", (u["id"],)).fetchone()
        if not security.verify_password(body.password, row["pw_hash"]):
            raise HTTPException(403, "Password is wrong.")
        if u["role"] == "admin" and c.execute("SELECT count(*) AS n FROM users WHERE role='admin'").fetchone()["n"] <= 1:
            raise HTTPException(400, "You are the only admin. Make someone else admin first.")
        purge_user(c, u["id"])
    response.delete_cookie(security.COOKIE, path="/")
    return {"ok": True}
