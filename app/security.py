"""Passwords, sessions, rate limiting, request guards."""
import base64
import datetime as dt
import hashlib
import hmac
import os
import secrets

from fastapi import HTTPException, Request

from . import config, db

COOKIE = "fm_session"


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        salt, want = base64.b64decode(s), base64.b64decode(h)
        got = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(got, want)
    except Exception:
        return False


_DUMMY = hash_password("not-a-real-password")   # so unknown users cost the same time as wrong passwords


def _th(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(c, user_id: int) -> str:
    tok = secrets.token_urlsafe(32)
    c.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (%s,%s,%s)",
              (_th(tok), user_id, dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=config.SESSION_DAYS)))
    return tok


def drop_session(c, token: str):
    c.execute("DELETE FROM sessions WHERE token_hash=%s", (_th(token),))


def client_ip(request: Request) -> str:
    if config.TRUST_PROXY:
        xf = request.headers.get("x-forwarded-for")
        if xf:
            return xf.split(",")[0].strip()
    return request.client.host if request.client else "?"


def throttle(c, key: str, limit: int, window_s: int):
    """Raise 429 once `key` was hit `limit` times in `window_s` seconds. Shared across all server processes."""
    n = c.execute("SELECT count(*) AS n FROM rate_events WHERE key=%s AND at > now() - (%s * interval '1 second')",
                  (key, window_s)).fetchone()["n"]
    if n >= limit:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")


def hit(c, key: str):
    c.execute("INSERT INTO rate_events(key) VALUES (%s)", (key,))


def user_from_request(request: Request):
    tok = request.cookies.get(COOKIE)
    if not tok:
        return None
    with db.conn() as c:
        return c.execute(
            """SELECT u.id, u.username, u.role, u.theme, u.quota_bytes FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=%s AND s.expires_at > now()""", (_th(tok),)).fetchone()


def require_user(request: Request):
    u = user_from_request(request)
    if not u:
        raise HTTPException(401, "Please sign in.")
    return u


def require_admin(request: Request):
    u = require_user(request)
    if u["role"] != "admin":
        raise HTTPException(403, "Admins only.")
    return u


def quota_for(u) -> int:
    if u["quota_bytes"] is not None:
        return int(u["quota_bytes"])
    return config.QUOTA_GB * (1 << 30)


def set_cookie(response, tok: str):
    response.set_cookie(COOKIE, tok, max_age=config.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=config.SECURE_COOKIE, path="/")
