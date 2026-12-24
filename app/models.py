"""Model files: located in FM_MODELS_DIR, downloaded (resumable) the first time they are needed."""
import os
import urllib.request
import zipfile

from . import config

ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
FILES = {
    "yunet": ("face_detection_yunet_2023mar.onnx", ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx"),
    "sface": ("face_recognition_sface_2021dec.onnx", ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx"),
}
ARCFACE_ZIP = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
GLINT_ZIP = "https://github.com/deepinsight/insightface/releases/download/v0.7/antelopev2.zip"


def _fetch(url, dest, min_bytes):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for _ in range(6):
        have = tmp.stat().st_size if tmp.exists() else 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "ab" if r.status == 206 else "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
        except Exception:
            continue
        if tmp.exists() and tmp.stat().st_size >= min_bytes:
            os.replace(tmp, dest)
            return dest
    raise RuntimeError(f"could not download {url}")


def path(key) -> "os.PathLike":
    if key == "arcface":
        dest = config.MODELS_DIR / "w600k_r50.onnx"
        if not dest.exists():
            z = _fetch(ARCFACE_ZIP, config.MODELS_DIR / "buffalo_l.zip", 100_000_000)
            with zipfile.ZipFile(z) as zf, open(dest, "wb") as out:
                out.write(zf.read("w600k_r50.onnx"))
            z.unlink()
        return dest
    if key == "glint":
        dest = config.MODELS_DIR / "glintr100.onnx"
        if not dest.exists():
            z = _fetch(GLINT_ZIP, config.MODELS_DIR / "antelopev2.zip", 300_000_000)
            with zipfile.ZipFile(z) as zf, open(dest, "wb") as out:
                out.write(zf.read(next(n for n in zf.namelist() if n.endswith("glintr100.onnx"))))
            z.unlink()
        return dest
    name, url = FILES[key]
    dest = config.MODELS_DIR / name
    if not dest.exists():
        _fetch(url, dest, 200_000)
    return dest


def ensure():
    path("yunet")
    path("sface")                       # also used to align faces for ArcFace
    if config.RECOGNIZER in ("arcface", "glint"):
        path(config.RECOGNIZER)


if __name__ == "__main__":
    ensure()
    print("models ready in", config.MODELS_DIR)
