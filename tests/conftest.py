import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BASE = os.environ.get("FM_TEST_DATABASE_URL", "postgresql://postgres@localhost:54329/postgres")


@pytest.fixture(scope="session")
def env():
    import psycopg
    dbname = "fmtest_" + uuid.uuid4().hex[:8]
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{dbname}"')
    base = BASE.rsplit("/", 1)[0]
    os.environ["FM_DATABASE_URL"] = f"{base}/{dbname}"
    data = tempfile.mkdtemp(prefix="fmdata_")
    os.environ["FM_DATA_DIR"] = data
    os.environ["FM_SECURE_COOKIE"] = "0"
    os.environ["FM_VIDEO_SEGMENT_S"] = "5"          # force a multi-segment video in tests
    os.environ["FM_POLL_S"] = "0.05"
    os.environ["FM_SIGNUP_PER_HOUR"] = "1000"
    from app import config, db, main, worker   # noqa: E402  (import after env is set)
    from fastapi.testclient import TestClient
    with TestClient(main.app, base_url="http://testserver") as client:
        yield {"client": client, "config": config, "db": db, "worker": worker, "data": Path(data), "dbname": dbname}
    with psycopg.connect(BASE, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


@pytest.fixture(scope="session")
def media_files(tmp_path_factory):
    """A portrait, a no-face picture, and a 12 s video with the face in the middle."""
    import cv2
    from skimage import data
    d = tmp_path_factory.mktemp("media")
    face = cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR)
    noface = cv2.cvtColor(data.coffee(), cv2.COLOR_RGB2BGR)
    cv2.imwrite(str(d / "portrait.jpg"), face)
    cv2.imwrite(str(d / "portrait_flipped.jpg"), cv2.flip(face, 1))
    cv2.imwrite(str(d / "coffee.jpg"), noface)
    cv2.imwrite(str(d / "f.png"), cv2.resize(face, (640, 640)))
    cv2.imwrite(str(d / "n.png"), cv2.resize(noface, (640, 640)))
    # 3 s no face | 4 s face | 5 s no face   -> face visible roughly 3000..7000 ms
    lst = d / "list.txt"
    lst.write_text("file 'n.png'\nduration 3\nfile 'f.png'\nduration 4\nfile 'n.png'\nduration 5\nfile 'n.png'\n")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", "fps=10,format=yuv420p",
                    "-c:v", "libx264", "-t", "12", str(d / "clip.mp4")], check=True)
    # a non-browser-friendly container/codec to exercise the proxy path
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / "clip.mp4"), "-c:v", "mpeg4", str(d / "old.avi")], check=True)
    return d
