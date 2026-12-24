"""Stress test: how much do blur, low resolution, compression, rotation and lighting hurt matching,
and do they make *different* people look alike? Uses the same labelled pairs file as eval_pairs.py.

    FM_RECOGNIZER=arcface python scripts/stress_eval.py PAIRS.csv IMAGE_DIR
"""
import csv
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import config, faces as F  # noqa: E402


def degrade(img):
    h, w = img.shape[:2]
    out = {}
    out["blur s=2"] = cv2.GaussianBlur(img, (0, 0), 2)
    out["blur s=4"] = cv2.GaussianBlur(img, (0, 0), 4)
    small = cv2.resize(img, (max(1, w // 3), max(1, h // 3)), interpolation=cv2.INTER_AREA)
    out["low-res 1/3"] = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    out["jpeg q10"] = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 10])[1], 1)
    for a in (-20, 20):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
        out[f"rotate {a:+d}°"] = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)
    out["dark x0.5"] = cv2.convertScaleAbs(img, alpha=0.5)
    out["bright x1.6"] = cv2.convertScaleAbs(img, alpha=1.6)
    noise = np.random.default_rng(0).normal(0, 18, img.shape)
    out["noise"] = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return out


def main(pairs_csv, folder):
    rows = list(csv.DictReader(open(pairs_csv)))
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in rows:
        find(r["file_x"]); find(r["file_y"])
        if r["Decision"].strip().lower() == "yes":
            parent[find(r["file_x"])] = find(r["file_y"])
    names = sorted(parent)
    orig, imgs = {}, {}
    for n in names:
        img, _ = F.load_image(os.path.join(folder, n))
        fs = F.analyze(img, min_face=20, want_crops=False)
        if fs:
            f = max(fs, key=lambda f: f.w * f.h)
            orig[n], imgs[n] = f.emb, img
    ident = {n: find(n) for n in orig}
    same, imp = {}, {}
    for n, img in imgs.items():
        for label, d in degrade(img).items():
            fs = F.analyze(d, min_face=20, want_crops=False)
            if not fs:
                same.setdefault(label, []).append(None)
                continue
            e = max(fs, key=lambda f: f.w * f.h).emb
            same.setdefault(label, []).append(float(np.dot(e, orig[n])))
            for m in orig:
                if ident[m] != ident[n]:
                    imp.setdefault(label, []).append(float(np.dot(e, orig[m])))
    print(f"recognizer={config.RECOGNIZER}; {len(orig)} images, {len(set(ident.values()))} identities")
    print(f"{'degradation':14s} {'face lost':>9s} {'same-person sim (median / 10th pct)':>38s} {'closest impostor':>18s}")
    allsame = []
    for label in same:
        v = [x for x in same[label] if x is not None]
        lost = sum(x is None for x in same[label])
        allsame += v
        print(f"{label:14s} {lost:>9d} {np.median(v):>20.3f} / {np.percentile(v, 10):.3f} {max(imp[label]):>18.3f}")
    allimp = [x for v in imp.values() for x in v]
    print(f"\nacross all degradations: closest impostor {max(allimp):.3f}; 99.9th percentile {np.percentile(allimp, 99.9):.3f}")
    for t in (0.30, 0.34, 0.38, 0.42, 0.46, 0.50):
        found = np.mean(np.array(allsame) >= t) * 100
        wrong = np.mean(np.array(allimp) >= t) * 100
        print(f"  threshold {t:.2f}: same person still found {found:5.1f}%   impostors wrongly matched {wrong:6.3f}%")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
