"""Passwords, sessions, rate limiting, request guards."""
import base64
import datetime as dt
import hashlib
import hmac
import os
import re
import secrets

from fastapi import HTTPException, Request

from . import config, db

COOKIE = "fm_session"
NO_PASSWORD = "!"          # pw_hash of the local owner until a password is set; never verifies
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "cf-connecting-ip", "tailscale-user-login")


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


def open_owner(c):
    """The account everyone at this PC uses when no login is needed, or None when people must sign in.

    Never opens an install that has more than one account, that other devices can reach, or (unless FM_LOGIN=0 asks for
    it) whose account has a password, so an update can't silently remove a login.
    """
    if config.LOGIN == "1" or not config.LOCAL_ONLY:
        return None
    rows = c.execute("SELECT id, username, role, theme, quota_bytes, pw_hash FROM users ORDER BY id LIMIT 2").fetchall()
    if len(rows) != 1:
        return None
    u = rows[0]
    return u if u["pw_hash"] == NO_PASSWORD or config.LOGIN == "0" else None


def ensure_local_owner(c):
    """First start without a login: create the one local account. Safe to call from every server process."""
    if config.LOGIN == "1" or not config.LOCAL_ONLY or (config.SETUP_CODE and config.LOGIN != "0"):
        return
    with c.transaction():
        c.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
        if c.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0:
            c.execute("INSERT INTO users(username, pw_hash, role, quota_bytes) VALUES ('owner', %s, 'admin', 0)",
                      (NO_PASSWORD,))           # quota 0 = no limit: it is their own disk


def check_local_request(request: Request):
    """Without a login the browser is the only proof of who is asking, so accept only this PC's own FaceMatch page."""
    h = request.headers
    host = re.sub(r":\d+$", "", h.get("host", "").lower())
    if host not in LOCAL_HOSTS or any(k in h for k in PROXY_HEADERS):      # DNS rebinding, tunnels, reverse proxies
        raise HTTPException(403, "FaceMatch has no login here, so it only opens on this PC, at http://localhost. "
                                 "To use it from elsewhere, set FM_LOGIN=1 in .env.")
    # Other sites, and other programs' pages on localhost, may not load photos or call the API.
    if h.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Cross-site request blocked")


def user_from_request(request: Request):
    with db.conn() as c:
        owner = open_owner(c)
        if owner:
            check_local_request(request)
            return owner
        tok = request.cookies.get(COOKIE)
        if not tok:
            return None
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
