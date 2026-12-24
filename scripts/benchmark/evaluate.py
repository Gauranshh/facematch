"""Benchmark FaceMatch-style face search on LFW + a relatives subset.
Usage: python evaluate.py lfw_emb.npz pairs.txt OUT.json"""
import json, sys, zlib
import numpy as np

D = np.load(sys.argv[1])
names, files, quals, found = D["names"], D["files"], D["quals"], D["found"]
# LFW files a few people under two spellings; count those as the same person (raw numbers are reported too)
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from evaluate_rel import MOTHER_CHILD, FATHER_CHILD, SIBLINGS, TWINS, ALIASES  # noqa
RAW = "--raw" in sys.argv
raw_names = names.copy()
if not RAW:
    names = np.array([ALIASES.get(n, n) for n in names])
N = len(names)
uniq, lab = np.unique(names, return_inverse=True)
print("images", N, "identities", len(uniq), "with 2+ images", int((np.bincount(lab) >= 2).sum()))

# ---------- relatives that appear in LFW (first-degree, public knowledge) ----------
sys.path.insert(0, __file__.rsplit("/", 1)[0])

idx = {n: np.where(names == n)[0] for n in set(sum(MOTHER_CHILD + FATHER_CHILD + SIBLINGS + TWINS, ()))}


def kin_pairs(rel):
    out = []
    for a, b in rel:
        for i in idx[a]:
            for j in idx[b]:
                out.append((i, j))
    return np.array(out)


KIN = {"mother-child": kin_pairs(MOTHER_CHILD), "father-child": kin_pairs(FATHER_CHILD), "siblings": kin_pairs(SIBLINGS)}
KIN["all relatives"] = np.concatenate(list(KIN.values()))
KIN["identical twins"] = kin_pairs(TWINS)

# ---------- LFW official 6000 pairs ----------
pairs = []
with open(sys.argv[2]) as f:
    f.readline()
    for line in f:
        p = line.split()
        if len(p) == 3:
            pairs.append((p[0], int(p[1]), p[0], int(p[2]), 1))
        elif len(p) == 4:
            pairs.append((p[0], int(p[1]), p[2], int(p[3]), 0))
key = {(n, f): i for i, (n, f) in enumerate(zip(raw_names, files))}
P = np.array([(key[(a, f"{a}_{i:04d}.jpg")], key[(b, f"{b}_{j:04d}.jpg")], s) for a, i, b, j, s in pairs])


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def variants():
    for m in [m for m in ("sface", "arcface", "glint") if m in D]:
        yield m, unit(D[m])
        yield m + "+flip", unit(D[m] + D[m + "_flip"])


BINS = np.linspace(-1, 1, 4001)


def pair_hists(E, keep, ids_ok):
    """Histogram of similarities over all gallery pairs (i<j), split positive/negative.
    keep: bool mask of images used; ids_ok: bool mask over identities included."""
    sel = np.where(keep & ids_ok[lab])[0]
    pos = np.zeros(len(BINS) - 1); neg = np.zeros(len(BINS) - 1)
    Es, L = E[sel], lab[sel]
    for s in range(0, len(sel), 1024):
        S = Es[s:s + 1024] @ Es.T
        same = L[s:s + 1024, None] == L[None, :]
        upper = np.arange(s, s + len(S))[:, None] < np.arange(len(sel))[None, :]
        pos += np.histogram(S[same & upper], BINS)[0]
        neg += np.histogram(S[~same & upper], BINS)[0]
    return pos, neg


def pr_at(pos, neg, t):
    k = np.searchsorted(BINS, t) - 0       # bins with left edge >= t
    tp, fp = pos[k:].sum(), neg[k:].sum()
    return (tp / max(tp + fp, 1)), tp / max(pos.sum(), 1), int(tp), int(fp)


def calibrate(pos, neg, target):
    """Lowest threshold whose precision is >= target (and stays >= target above it)."""
    best = None
    for k in range(len(BINS) - 2, 0, -1):
        tp, fp = pos[k:].sum(), neg[k:].sum()
        if tp + fp == 0:
            continue
        if tp / (tp + fp) >= target and tp >= 50:     # ignore the few top bins (LFW has some duplicate photos under two names)
            best = BINS[k]
    return float(best) if best is not None else None


# identity split: calibrate thresholds on half the people, report on the other half
h = np.array([zlib.crc32(n.encode()) % 2 for n in uniq])
CAL, TEST = h == 0, h == 1
ALL = np.ones(len(uniq), bool)

# quality gate (what the app will enforce): detected, eyes >= 24 px apart, near-frontal, not blurry
q_score, q_size, q_eye, q_yaw, q_roll, q_sharp = quals.T
GOOD = found & (q_eye >= 24) & (np.abs(q_yaw) <= 0.35) & (q_sharp >= 60)
print("quality gate keeps", int(GOOD.sum()), "of", N)

report = {"images": int(N), "identities": int(len(uniq)), "quality_kept": int(GOOD.sum()), "models": {}}
for name, E in variants():
    r = {}
    sims = (E[P[:, 0]] * E[P[:, 1]]).sum(1)
    accs = [((sims >= t) == P[:, 2]).mean() for t in np.linspace(0, 1, 501)]
    r["lfw_6000_pairs_best_accuracy"] = round(float(max(accs)), 4)
    for gate_name, keep in (("all_faces", np.ones(N, bool)), ("quality_gated", GOOD)):
        pc, nc = pair_hists(E, keep, CAL)
        pt, nt = pair_hists(E, keep, TEST)
        pa, na = pair_hists(E, keep, ALL)
        g = {"pairs_pos": int(pa.sum()), "pairs_neg": int(na.sum())}
        for target in (0.98, 0.99, 0.995):
            t = calibrate(pc, nc, target)
            if t is None:
                continue
            prec, rec, tp, fp = pr_at(pt, nt, t)
            pf, rf, _, _ = pr_at(pa, na, t)
            kin = {}
            for kname, kp in KIN.items():
                kk = kp[keep[kp[:, 0]] & keep[kp[:, 1]]]
                s = (E[kk[:, 0]] * E[kk[:, 1]]).sum(1)
                kin[kname] = {"pairs": int(len(kk)), "false_matches": int((s >= t).sum()),
                              "false_match_rate": round(float((s >= t).mean()) if len(kk) else 0, 4)}
            g[f"target_{target}"] = {"threshold": round(t, 3), "heldout_precision": round(prec, 4), "heldout_recall": round(rec, 4),
                                     "heldout_tp": tp, "heldout_fp": fp, "all_precision": round(pf, 4), "all_recall": round(rf, 4),
                                     "relatives": kin}
        for t in (0.36, 0.38, 0.40, 0.42, 0.45, 0.50):
            prec, rec, tp, fp = pr_at(pa, na, t)
            ptq, rtq, _, _ = pr_at(pt, nt, t)
            kin = {}
            for kname, kp in KIN.items():
                kk = kp[keep[kp[:, 0]] & keep[kp[:, 1]]]
                s_ = (E[kk[:, 0]] * E[kk[:, 1]]).sum(1)
                kin[kname] = round(float((s_ >= t).mean()) if len(kk) else 0, 4)
            g[f"fixed_{t:.2f}"] = {"precision": round(prec, 4), "recall": round(rec, 4), "fp": fp, "tp": tp,
                                   "heldout_precision": round(ptq, 4), "heldout_recall": round(rtq, 4), "relatives_false_match_rate": kin}
        # the app's current default thresholds, for comparison
        cur = 0.363 if name.startswith("sface") else 0.38
        prec, rec, tp, fp = pr_at(pa, na, cur)
        g["current_default"] = {"threshold": cur, "precision": round(prec, 4), "recall": round(rec, 4), "fp": fp,
                                "mother_child_false_match_rate": round(float(((E[KIN['mother-child'][:, 0]] * E[KIN['mother-child'][:, 1]]).sum(1) >= cur).mean()), 4)}
        r[gate_name] = g
    report["models"][name] = r
    print(name, json.dumps(r["quality_gated"].get("target_0.99", {}))[:400], flush=True)
json.dump(report, open(sys.argv[3], "w"), indent=1)


# ---------- extra studies on the strongest variants ----------
def study(name, E, t, extra=0.08, margin=0.05):
    out = {"threshold": t}
    # 1) pairs where at least one face fails the quality gate: precision at t and at t+extra
    bad = ~GOOD
    pos = neg = posx = negx = posg = negg = 0
    for s in range(0, N, 1024):
        S = E[s:s + 1024] @ E.T
        same = lab[s:s + 1024, None] == lab[None, :]
        upper = np.arange(s, min(s + 1024, N))[:, None] < np.arange(N)[None, :]
        weak = (bad[s:s + 1024, None] | bad[None, :]) & upper
        strong = (~bad[s:s + 1024, None] & ~bad[None, :]) & upper
        pos += (S >= t)[same & weak].sum(); neg += (S >= t)[~same & weak].sum()
        posx += (S >= t + extra)[same & weak].sum(); negx += (S >= t + extra)[~same & weak].sum()
        posg += (S >= t)[same & strong].sum(); negg += (S >= t)[~same & strong].sum()
    out["weak_pairs_precision_at_t"] = round(pos / max(pos + neg, 1), 4)
    out["weak_pairs_precision_at_t_plus_extra"] = round(posx / max(posx + negx, 1), 4)
    out["good_pairs_precision_at_t"] = round(posg / max(posg + negg, 1), 4)
    out["lowq_extra"] = extra
    # 2) multi-photo enrolment: 3 photos -> centroid, search everything else
    tp = fp = P_ = 0
    tp1 = fp1 = 0
    for k in np.where(np.bincount(lab) >= 4)[0]:
        ids = np.where((lab == k) & GOOD)[0]
        if len(ids) < 4:
            continue
        enr, rest = ids[:3], np.setdiff1d(np.arange(N), ids[:3])
        c = E[enr].mean(0)                       # mean of the similarities to each enrolled photo (what the app does)
        s = E[rest] @ c
        hit = s >= t
        tp += (hit & (lab[rest] == k)).sum(); fp += (hit & (lab[rest] != k)).sum(); P_ += (lab[rest] == k).sum()
        s1 = E[rest] @ E[enr[0]]
        h1 = s1 >= t
        tp1 += (h1 & (lab[rest] == k)).sum(); fp1 += (h1 & (lab[rest] != k)).sum()
    out["enrol_1_photo"] = {"precision": round(tp1 / max(tp1 + fp1, 1), 4), "recall": round(tp1 / max(P_, 1), 4), "fp": int(fp1)}
    out["enrol_3_photos"] = {"precision": round(tp / max(tp + fp, 1), 4), "recall": round(tp / max(P_, 1), 4), "fp": int(fp)}
    # 3) relatives + one "Not this person" click
    before = after = total = 0
    for a, b in MOTHER_CHILD + FATHER_CHILD + SIBLINGS:
        for qa, qb in ((a, b), (b, a)):
            A, B = idx[qa], idx[qb]
            if len(B) < 2:
                continue
            q, ng = E[A[0]], E[B[0]]
            for j in B[1:]:
                sq, sn = float(E[j] @ q), float(E[j] @ ng)
                total += 1
                before += sq >= t
                after += (sq >= t) and ((1 - sn) > (1 - sq) + margin)
    out["relatives_after_one_reject"] = {"relative_photos": total, "false_matches_before": int(before), "false_matches_after": int(after)}
    # 4) relatives' similarity distribution vs strangers
    rel = KIN["all relatives"]
    sr = (E[rel[:, 0]] * E[rel[:, 1]]).sum(1)
    rng = np.random.default_rng(0)
    ri, rj = rng.integers(0, N, 200000), rng.integers(0, N, 200000)
    m = lab[ri] != lab[rj]
    ss = (E[ri[m]] * E[rj[m]]).sum(1)
    sp = []
    for k in np.where(np.bincount(lab) >= 2)[0][:2000]:
        ids = np.where(lab == k)[0]
        sp.append(float(E[ids[0]] @ E[ids[1]]))
    out["similarity_mean"] = {"same_person": round(float(np.mean(sp)), 3), "relatives": round(float(sr.mean()), 3),
                              "strangers": round(float(ss.mean()), 3), "relatives_p99": round(float(np.quantile(sr, 0.99)), 3),
                              "strangers_p9999": round(float(np.quantile(ss, 0.9999)), 3)}
    return out


studies = {}
STUDY_T = {"sface": 0.363, "arcface": 0.40, "glint": 0.45}
for name, E in variants():
    t = STUDY_T.get(name)
    if t is not None:
        studies[name] = study(name, E, t)
        print(name, json.dumps(studies[name]), flush=True)
report["studies"] = studies
json.dump(report, open(sys.argv[3], "w"), indent=1)
