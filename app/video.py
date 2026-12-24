"""ffmpeg / ffprobe helpers: probing, frame sampling, thumbnails, browser-playable proxy."""
import json
import subprocess

import numpy as np

from . import config


class VideoError(Exception):
    pass


def probe(path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise VideoError("ffprobe failed: " + r.stderr.strip()[:300])
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"
              and s.get("disposition", {}).get("attached_pic", 0) == 0), None)
    if not v:
        raise VideoError("no video stream")
    a = next((s for s in j["streams"] if s.get("codec_type") == "audio"), None)
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int((v.get("tags") or {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    dur = float(j.get("format", {}).get("duration") or v.get("duration") or 0)
    created = (j.get("format", {}).get("tags") or {}).get("creation_time")
    return {"width": w, "height": h, "duration": dur, "vcodec": v.get("codec_name"),
            "acodec": a.get("codec_name") if a else None, "format": j.get("format", {}).get("format_name", ""),
            "created": created}


def playable_in_browser(info) -> bool:
    fmt = info["format"]
    ok_container = "mp4" in fmt or "webm" in fmt
    ok_v = info["vcodec"] in ("h264", "vp8", "vp9", "av1")
    ok_a = info["acodec"] in (None, "aac", "mp3", "opus", "vorbis")
    return ok_container and ok_v and ok_a


def frame_size(info, max_side):
    w, h = info["width"], info["height"]
    s = min(1.0, max_side / max(w, h))
    return max(2, int(w * s) // 2 * 2), max(2, int(h * s) // 2 * 2)


def frames(path, info, start_s, length_s, fps=None, max_side=None):
    """Yield (timestamp_ms, BGR frame) sampled at `fps` between start_s and start_s+length_s."""
    fps = fps or config.VIDEO_FPS
    W, H = frame_size(info, max_side or config.VIDEO_MAX_SIDE)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "2", "-ss", f"{start_s:.3f}", "-t", f"{length_s:.3f}",
           "-i", str(path), "-an", "-sn", "-vf", f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=W * H * 3 * 2)
    n = 0
    size = W * H * 3
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield int((start_s + n / fps) * 1000), np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            n += 1
    finally:
        p.stdout.close()
        if p.poll() is None:
            p.kill()
        err = p.stderr.read().decode(errors="ignore")[:300]
        p.stderr.close()
        p.wait()
    if n == 0 and p.returncode not in (0, None) and err:
        raise VideoError("decode failed: " + err)


def thumbnail(path, at_s, width=480) -> bytes:
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0, at_s):.2f}", "-i", str(path),
                        "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "-"],
                       capture_output=True, timeout=120)
    return r.stdout


def make_proxy(src, dst, height=720):
    tmp = str(dst) + ".part.mp4"
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-vf", f"scale=-2:'min({height},ih)'",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise VideoError("proxy failed: " + r.stderr[-300:])
    import os
    os.replace(tmp, dst)
