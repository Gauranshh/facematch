"""All settings come from environment variables (see .env.example)."""
import os
from pathlib import Path


def _i(name, default):
    return int(os.environ.get(name, default))


def _f(name, default):
    return float(os.environ.get(name, default))


def _b(name, default=False):
    return os.environ.get(name, "1" if default else "0").lower() in ("1", "true", "yes", "on")


DATABASE_URL = os.environ.get("FM_DATABASE_URL", "postgresql://facematch:facematch@localhost:5432/facematch")
DATA_DIR = Path(os.environ.get("FM_DATA_DIR", "./data")).resolve()
MODELS_DIR = Path(os.environ.get("FM_MODELS_DIR", Path(__file__).resolve().parent.parent / "models")).resolve()
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# ---- access -------------------------------------------------------------
# "" = no login on a fresh install used only on this PC | "1" = always ask | "0" = never ask (needs exactly one account).
LOGIN = {"1": "1", "true": "1", "yes": "1", "on": "1", "0": "0", "false": "0", "no": "0", "off": "0"}.get(
    os.environ.get("FM_LOGIN", "").strip().lower(), "")
# The address the port is published on. Anything but this PC itself, or an unknown address, always means a login.
BIND = os.environ.get("FM_BIND", "").strip()
LOCAL_ONLY = BIND in ("127.0.0.1", "localhost", "::1", "[::1]")
SIGNUP_OPEN = _b("FM_SIGNUP", True)           # anyone may create an account
SETUP_CODE = os.environ.get("FM_SETUP_CODE", "")  # required to create the very first (admin) account
SECURE_COOKIE = _b("FM_SECURE_COOKIE", False)   # set 1 behind HTTPS
TRUST_PROXY = _b("FM_TRUST_PROXY", False)
SESSION_DAYS = _i("FM_SESSION_DAYS", 30)
SIGNUP_PER_HOUR = _i("FM_SIGNUP_PER_HOUR", 10)   # per IP address

# ---- uploads ------------------------------------------------------------
CHUNK_MB = _i("FM_CHUNK_MB", 8)
MAX_FILE_GB = _i("FM_MAX_FILE_GB", 200)
QUOTA_GB = _i("FM_QUOTA_GB", 100)            # per user, 0 = unlimited
MIN_FREE_GB = _i("FM_MIN_FREE_GB", 2)         # refuse uploads when the disk is nearly full
UPLOAD_TTL_H = _i("FM_UPLOAD_TTL_H", 72)

# ---- faces --------------------------------------------------------------
# arcface (default, best on relatives) | glint (4x slower) | sface (fast, confuses relatives)
RECOGNIZER = os.environ.get("FM_RECOGNIZER", "arcface")
EMB_DIM = 128 if RECOGNIZER == "sface" else 512
FLIP = _b("FM_FLIP", False)                      # also embed the mirrored face and average (2x embed time; no gain measured on LFW)
# Calibrated on LFW (13,233 photos, 5,749 people) plus relatives in it; see BENCHMARK.md.
# arcface 0.40: 99.95% precision, 99.8% recall, 0 mother/father-child matches. 0.45-0.50 also keeps siblings out.
MATCH_THRESHOLD = _f("FM_MATCH_THRESHOLD", {"sface": 0.50, "arcface": 0.40, "glint": 0.50}.get(RECOGNIZER, 0.40))
# quality gate: faces below these give unreliable signatures (and are what make relatives look alike)
MIN_EYE_PX = _f("FM_MIN_EYE_PX", 24)             # pixels between the eyes
MAX_YAW = _f("FM_MAX_YAW", 0.35)                  # head turn (0 = facing camera, 0.5 = profile)
MIN_SHARPNESS = _f("FM_MIN_SHARPNESS", 60)        # Laplacian variance of the aligned face; lower = blurry / beauty-filtered
LOWQ_EXTRA = _f("FM_LOWQ_EXTRA", 0.05)        # extra similarity required when a face fails the quality gate
REJECT_MARGIN = _f("FM_REJECT_MARGIN", 0.05)      # "Not this person": hide faces that are not clearly closer to you
MIN_FACE_PX = _i("FM_MIN_FACE_PX", 48)          # smaller faces give unreliable signatures and cause false matches
DET_SCORE = _f("FM_DET_SCORE", 0.9)
PHOTO_MAX_SIDE = _i("FM_PHOTO_MAX_SIDE", 1600)   # photos are analysed at this size; raise to catch very small faces in big group shots

# ---- video --------------------------------------------------------------
VIDEO_FPS = _f("FM_VIDEO_FPS", 1.0)             # frames analysed per second of video
VIDEO_SEGMENT_S = _i("FM_VIDEO_SEGMENT_S", 600)  # long videos are split across workers
VIDEO_MAX_SIDE = _i("FM_VIDEO_MAX_SIDE", 960)
TRACK_GAP_S = _f("FM_TRACK_GAP_S", 4.0)          # same face seen again within this gap = same appearance
VIDEO_PROXY = _b("FM_VIDEO_PROXY", True)         # make a browser-playable copy of non-H.264 videos

# ---- workers ------------------------------------------------------------
WORKER_ID = os.environ.get("HOSTNAME", "w") + f"-{os.getpid()}"
JOB_STALE_S = _i("FM_JOB_STALE_S", 300)
JOB_MAX_ATTEMPTS = _i("FM_JOB_MAX_ATTEMPTS", 3)
POLL_S = _f("FM_POLL_S", 1.0)
DB_POOL = _i("FM_DB_POOL", 12)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif", ".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".3gp", ".wmv", ".flv", ".mpg", ".mpeg", ".ts"}

VIDEO_MIN_FACE_PX = _i("FM_VIDEO_MIN_FACE_PX", 40)
TRACK_SIM = _f("FM_TRACK_SIM", 0.50)             # frames' faces closer than this are the same appearance
