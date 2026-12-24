"""Where files live. Everything is under FM_DATA_DIR so one volume (local disk, RAID, NAS mount) holds it all:

  data/incoming/<upload-id>.part      resumable upload in progress
  data/media/<user>/<ab>/<id>.<ext>  originals (sharded so no directory grows huge)
  data/thumbs/<ab>/<id>.jpg           grid thumbnails
  data/proxy/<ab>/<id>.mp4            browser-playable copies of videos
"""
import os
import shutil
import time
from pathlib import Path

from . import config


def root() -> Path:
    return config.DATA_DIR


def ensure_dirs():
    for d in ("incoming", "media", "thumbs", "proxy", "view"):
        (root() / d).mkdir(parents=True, exist_ok=True)


def shard(media_id: int) -> str:
    return f"{media_id % 256:02x}"


def incoming(upload_id) -> Path:
    return root() / "incoming" / f"{upload_id}.part"


def media_rel(user_id: int, media_id: int, ext: str) -> str:
    return f"media/{user_id}/{shard(media_id)}/{media_id}{ext}"


def thumb_path(media_id: int) -> Path:
    return root() / "thumbs" / shard(media_id) / f"{media_id}.jpg"


def proxy_path(media_id: int) -> Path:
    return root() / "proxy" / shard(media_id) / f"{media_id}.mp4"


def abspath(rel: str) -> Path:
    """Paths come from our own database, never from a request. Symlinks are allowed on purpose: an imported
    folder is linked in place instead of copied (see app/import_folder.py)."""
    p = Path(os.path.normpath(root() / rel))
    if root() not in p.parents:
        raise ValueError("path escapes data dir")
    return p


def write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def free_bytes() -> int:
    return shutil.disk_usage(root()).free


def remove_media_files(media_id: int, rel: str):
    for p in (abspath(rel), thumb_path(media_id), proxy_path(media_id), root() / "view" / shard(media_id) / f"{media_id}.jpg"):
        try:
            p.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def sweep_incoming(max_age_h: int) -> int:
    n, cutoff = 0, time.time() - max_age_h * 3600
    d = root() / "incoming"
    if d.exists():
        for f in d.iterdir():
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    return n
