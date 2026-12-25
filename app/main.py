"""FaceMatch API server. Run with:  gunicorn -k uvicorn.workers.UvicornWorker -w 4 app.main:app"""
import contextlib
import logging

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, config, db, models, security, storage
from .api_admin import router as admin_router
from .api_auth import router as auth_router
from .api_media import router as media_router
from .api_search import router as search_router

log = logging.getLogger("facematch")


@contextlib.asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    storage.ensure_dirs()
    db.init_schema()
    db.pool()
    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        security.ensure_local_owner(c)
        if security.open_owner(c):
            log.info("No login: FaceMatch opens straight away, on this PC only. Set FM_LOGIN=1 to ask for one.")
        elif config.LOGIN == "0":
            log.warning("FM_LOGIN=0 is ignored and people must sign in: it needs FM_BIND=127.0.0.1 and exactly one account.")
        elif n == 0 and config.SETUP_CODE:
            log.info("No accounts yet. The first sign-up needs the setup code from FM_SETUP_CODE.")
    try:
        models.ensure()
    except Exception as e:     # search-by-photo will report this; the rest of the site still works
        log.warning("Models not available yet: %s", e)
    yield
    db.close()


app = FastAPI(title="FaceMatch", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "media-src 'self' blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


@app.middleware("http")
async def guard(request: Request, call_next):
    # CSRF: a cross-site page can't forge state-changing requests (cookie is SameSite=Lax as well)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
            return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
    resp = await call_next(request)
    h = resp.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"      # other sites can't embed photos
    h["Content-Security-Policy"] = CSP
    h["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    if config.SECURE_COOKIE:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/") and "cache-control" not in h:
        h["Cache-Control"] = "no-store"
    return resp


@app.get("/healthz")
def healthz():
    with db.conn() as c:
        c.execute("SELECT 1")
    return {"ok": True, "version": __version__}


for r in (auth_router, media_router, search_router, admin_router):
    app.include_router(r)


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def sw():
    return FileResponse(config.WEB_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/privacy")
def privacy():
    return FileResponse(config.WEB_DIR / "privacy.html")


@app.get("/offline")
def offline():
    return FileResponse(config.WEB_DIR / "offline.html")


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")
