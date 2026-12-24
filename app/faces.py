"""Face detection + embedding. One detector/recognizer per thread (OpenCV objects are not thread-safe)."""
import threading
from dataclasses import dataclass

import cv2
import numpy as np

from . import config, models

_tl = threading.local()


@dataclass
class Face:
    x: int
    y: int
    w: int
    h: int
    score: float
    emb: np.ndarray            # L2-normalised float32, length config.EMB_DIM
    crop: bytes = b""          # 96px JPEG for result thumbnails
    eye_px: float = 0.0        # distance between the eyes in original pixels (how much detail the signature has)
    yaw: float = 0.0           # nose offset from the eye midpoint / eye distance: 0 = facing the camera, +-0.5 = profile
    sharp: float = 0.0         # variance of the Laplacian on the aligned 112x112 face: low = blurry / smoothed
    good: bool = True          # passes the quality gate (config.MIN_EYE_PX, MAX_YAW, MIN_SHARPNESS)


def _det():
    d = getattr(_tl, "det", None)
    if d is None:
        d = cv2.FaceDetectorYN.create(str(models.path("yunet")), "", (320, 320), config.DET_SCORE, 0.3, 5000)
        _tl.det = d
    return d


def _rec():
    r = getattr(_tl, "rec", None)
    if r is None:
        if config.RECOGNIZER == "sface":
            r = cv2.FaceRecognizerSF.create(str(models.path("sface")), "")
        else:                                   # arcface (w600k_r50) or glint (glintr100): same input format
            r = _ArcFace(models.path(config.RECOGNIZER))
        _tl.rec = r
    return r


class _ArcFace:
    """ArcFace-family models (w600k_r50, glintr100) through cv2.dnn, aligned with the same 5-point warp SFace uses."""

    def __init__(self, p):
        self.net = cv2.dnn.readNetFromONNX(str(p))
        self.al = cv2.FaceRecognizerSF.create(str(models.path("sface")), "")

    def alignCrop(self, img, row):
        return self.al.alignCrop(img, row)

    def feature(self, aligned):
        blob = cv2.dnn.blobFromImage(aligned, 1 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        self.net.setInput(blob)
        return self.net.forward().reshape(1, -1)


def _unit(v):
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def quality(row, aligned, scale=1.0):
    """Quality signals for one detection. `row` is a YuNet row (box, 5 landmarks, score); `aligned` the 112x112 crop.
    Returns (eye_px, yaw, sharp). Close relatives share face shape; what separates them is fine detail (skin texture,
    eye and mouth shape), so blurry, tiny or turned faces are the ones that cause family false matches."""
    lm = np.asarray(row[4:14], dtype=np.float32).reshape(5, 2)      # right eye, left eye, nose, mouth right, mouth left
    eye_d = float(np.linalg.norm(lm[1] - lm[0]))
    mid = (lm[0] + lm[1]) / 2
    yaw = float((lm[2, 0] - mid[0]) / max(eye_d, 1e-6))
    g = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY) if aligned.ndim == 3 else aligned
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    return eye_d / scale, yaw, sharp


def is_good(eye_px, yaw, sharp) -> bool:
    return eye_px >= config.MIN_EYE_PX and abs(yaw) <= config.MAX_YAW and sharp >= config.MIN_SHARPNESS


def embed(rec, aligned):
    """Signature of an aligned face. With FM_FLIP=1 the mirror image is embedded too and the two are averaged,
    which removes left/right lighting and pose bias and measurably lowers false matches."""
    v = _unit(rec.feature(aligned))
    if config.FLIP:
        v = _unit(v + _unit(rec.feature(np.ascontiguousarray(aligned[:, ::-1]))))
    return v


def _crop_jpg(img, x, y, w, h, size=96):
    H, W = img.shape[:2]
    m = int(0.35 * max(w, h))
    x0, y0, x1, y1 = max(0, x - m), max(0, y - m), min(W, x + w + m), min(H, y + h + m)
    c = img[y0:y1, x0:x1]
    if c.size == 0:
        return b""
    s = size / max(c.shape[:2])
    c = cv2.resize(c, (max(1, int(c.shape[1] * s)), max(1, int(c.shape[0] * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return buf.tobytes() if ok else b""


def _iou(a, b):
    ax1, ay1, ax2, ay2 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx1, by1, bx2, by2 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax2, bx2) - max(ax1, bx1)), max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def _scales(max_side, longest):
    """Detector working sizes. YuNet misses very large faces on big images (a selfie at 1600 px can find *no* face)
    and misses tiny faces on small images, so we look at several sizes and merge."""
    sizes = []
    for k in (1, 2, 4):
        side = min(longest, max_side // k)
        if side >= 240 and side not in sizes:
            sizes.append(side)
    return sizes or [min(longest, max_side)]


def analyze(img: np.ndarray, max_side: int = None, min_face: int = None, want_crops: bool = True) -> list:
    """Return every usable face in a BGR image. Coordinates are in the *input* image's pixels."""
    if img is None or img.size == 0:
        return []
    max_side = max_side or config.PHOTO_MAX_SIDE
    min_face = config.MIN_FACE_PX if min_face is None else min_face
    H, W = img.shape[:2]
    det = _det()
    cands = []                                   # (x, y, w, h, score, small_image, row) in original coordinates
    for side in _scales(max_side, max(H, W)):
        s = min(1.0, side / max(H, W))
        small = cv2.resize(img, (max(1, int(W * s)), max(1, int(H * s))), interpolation=cv2.INTER_AREA) if s < 1 else img
        det.setInputSize((small.shape[1], small.shape[0]))
        _, rows = det.detect(small)
        for r in (rows if rows is not None else []):
            cands.append((float(r[0]) / s, float(r[1]) / s, float(r[2]) / s, float(r[3]) / s, float(r[-1]), small, r))
    cands.sort(key=lambda c: -c[4])
    kept = []
    for c in cands:                              # the same face seen at two sizes: keep the most confident detection
        if min(c[2], c[3]) < min_face or c[2] <= 0 or c[3] <= 0:
            continue
        if all(_iou(c, k) < 0.3 for k in kept):
            kept.append(c)
    rec = _rec()
    out = []
    for x, y, w, h, score, small, row in kept:
        aligned = rec.alignCrop(small, row)
        emb = embed(rec, aligned)
        eye_px, yaw, sharp = quality(row, aligned, scale=small.shape[1] / W)
        xi, yi, wi, hi = int(max(0, x)), int(max(0, y)), int(w), int(h)
        out.append(Face(xi, yi, wi, hi, score, emb, _crop_jpg(img, xi, yi, wi, hi) if want_crops else b"",
                        eye_px, yaw, sharp, is_good(eye_px, yaw, sharp)))
    return out


def load_image(path_or_bytes, orient=True):
    """Decode any supported image (HEIC included) to BGR, honouring EXIF rotation. Returns (array, taken_at_text)."""
    arr, taken, _ = load_image_ex(path_or_bytes, orient)
    return arr, taken


def load_image_ex(path_or_bytes, orient=True, max_side=None):
    """Like load_image, but large JPEGs are decoded at reduced size (much faster) and the original size is returned too:
    (array, taken_at_text, (orig_width, orig_height))."""
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    import io
    max_side = max_side or config.PHOTO_MAX_SIDE
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else str(path_or_bytes)
    with Image.open(src) as im:
        w0, h0 = im.size
        taken = None
        try:
            ex = im.getexif()
            taken = ex.get(36867) or ex.get(306) or (ex.get_ifd(0x8769).get(36867) if hasattr(ex, "get_ifd") else None)
        except Exception:
            pass
        if im.format == "JPEG":              # the decoder can shrink by 1/2, 1/4, 1/8 almost for free
            k = 1
            while max(w0, h0) / (k * 2) >= max_side * 0.85 and k < 8:
                k *= 2
            if k > 1:
                im.draft("RGB", (w0 // k, h0 // k))
        if orient:
            im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        arr = np.ascontiguousarray(np.asarray(im)[:, :, ::-1])
    if orient and (arr.shape[1], arr.shape[0]) != (w0, h0) and arr.shape[1] < arr.shape[0] != (w0 < h0):
        w0, h0 = h0, w0
    return arr, taken, (w0, h0)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))
