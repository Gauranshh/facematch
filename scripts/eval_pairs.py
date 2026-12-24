"""Measure how well the configured recognizer separates the same person from different people.

    FM_RECOGNIZER=arcface python scripts/eval_pairs.py PAIRS.csv IMAGE_DIR

PAIRS.csv has columns file_x,file_y,Decision (Yes = same person). Prints accuracy at several thresholds and the
threshold that makes false matches rare. Use it with your own labelled pairs to pick FM_MATCH_THRESHOLD for your library.
"""
import csv
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import config, faces as F  # noqa: E402


def embed_all(folder, names):
    out = {}
    for n in sorted(names):
        img, _ = F.load_image(os.path.join(folder, n))
        fs = F.analyze(img, min_face=20, want_crops=False)
        if fs:
            out[n] = max(fs, key=lambda f: f.w * f.h).emb
    return out


def main(pairs_csv, folder):
    rows = list(csv.DictReader(open(pairs_csv)))
    names = {r["file_x"] for r in rows} | {r["file_y"] for r in rows}
    E = embed_all(folder, names)
    same, diff = [], []
    for r in rows:
        if r["file_x"] in E and r["file_y"] in E:
            s = float(np.dot(E[r["file_x"]], E[r["file_y"]]))
            (same if r["Decision"].strip().lower() == "yes" else diff).append(s)
    same, diff = np.array(same), np.array(diff)
    print(f"recognizer={config.RECOGNIZER}  faces found in {len(E)}/{len(names)} images  pairs: {len(same)} same, {len(diff)} different")
    print(f"same-person similarity:  mean {same.mean():.3f}  min {same.min():.3f}"
          f"   | different: mean {diff.mean():.3f}  max {diff.max():.3f}")
    ths = np.round(np.arange(0.20, 0.71, 0.02), 2)
    best = None
    print("threshold  missed-same  false-matches  (false match = different people shown as a match)")
    for t in ths:
        miss = (same < t).mean() * 100
        fm = (diff >= t).mean() * 100
        if best is None or miss + fm < best[0]:
            best = (miss + fm, t)
        print(f"  {t:.2f}     {miss:5.1f}%       {fm:5.1f}%")
    zero = diff.max() + 0.005
    print(f"best balanced threshold ~{best[1]:.2f};  zero false matches on this set needs >= {zero:.3f} "
          f"(misses {(same < zero).mean() * 100:.0f}% of true pairs)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
