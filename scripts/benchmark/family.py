"""Family scenario: search for person A in a library that holds A's photos, their relative B's photos, and all of LFW.
Each directed relative pair counts once (macro), so George W. Bush's 530 photos don't dominate.
Usage: python family.py lfw_emb.npz OUT.json"""
import json, sys
import numpy as np
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from evaluate_rel import MOTHER_CHILD, FATHER_CHILD, SIBLINGS, TWINS, ALIASES  # noqa
D = np.load(sys.argv[1])
names = np.array([ALIASES.get(n, n) for n in D["names"]]); N = len(names)
uniq, lab = np.unique(names, return_inverse=True)


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


idx = {n: np.where(names == n)[0] for n in set(sum(MOTHER_CHILD + FATHER_CHILD + SIBLINGS + TWINS, ()))}
REL = [("mother-child", MOTHER_CHILD), ("father-child", FATHER_CHILD), ("siblings", SIBLINGS), ("identical twins", TWINS)]
out = {}
for model in [m for m in ("sface", "arcface", "glint") if m in D]:
    E = unit(D[model])
    res = {}
    for t in (0.363, 0.40, 0.45, 0.50, 0.55):
        for enrol in (1, 3):
            per = []
            for kind, rel in REL:
                for a, b in rel:
                    for qa, qb in ((a, b), (b, a)):
                        A, B = idx[qa], idx[qb]
                        if len(A) < enrol:
                            continue
                        enr = A[:enrol]
                        rest = np.setdiff1d(np.arange(N), enr)
                        s = (E[rest] @ E[enr].T).mean(1)          # mean of similarities to each enrolled photo
                        hit = s >= t
                        own = lab[rest] == lab[A[0]]
                        relb = lab[rest] == lab[B[0]]
                        per.append(dict(kind=kind, pair=f"{qa}->{qb}", tp=int((hit & own).sum()), pos=int(own.sum()),
                                        rel_fp=int((hit & relb).sum()), rel_n=int(len(B)), other_fp=int((hit & ~own & ~relb).sum())))
            tp = sum(p["tp"] for p in per); fp = sum(p["rel_fp"] + p["other_fp"] for p in per); pos = sum(p["pos"] for p in per)
            macro_prec = np.mean([p["tp"] / (p["tp"] + p["rel_fp"] + p["other_fp"]) for p in per if p["tp"] + p["rel_fp"] + p["other_fp"] > 0])
            macro_rec = np.mean([p["tp"] / p["pos"] for p in per if p["pos"] > 0])
            leak = {k: round(float(np.mean([p["rel_fp"] / p["rel_n"] for p in per if p["kind"] == k])), 4) for k, _ in REL}
            pairs_with_leak = sum(1 for p in per if p["rel_fp"] > 0)
            res[f"t={t:.2f} enrol={enrol}"] = dict(precision_micro=round(tp / max(tp + fp, 1), 4), precision_macro=round(float(macro_prec), 4),
                                                   recall_macro=round(float(macro_rec), 4), relative_photo_leak=leak,
                                                   searches=len(per), searches_showing_a_relative=pairs_with_leak,
                                                   worst=[p["pair"] for p in sorted(per, key=lambda p: -p["rel_fp"] / p["rel_n"])[:3] if p["rel_fp"]])
    out[model] = res
    for k, v in res.items():
        print(model, k, v["precision_macro"], v["recall_macro"], v["relative_photo_leak"], v["searches_showing_a_relative"], "/", v["searches"], v["worst"])
json.dump(out, open(sys.argv[2], "w"), indent=1)
