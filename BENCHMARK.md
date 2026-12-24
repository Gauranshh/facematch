# Face-matching benchmark (FaceMatch 4.2)

**Question:** when you search with your photo, how often does FaceMatch show someone else, especially a close relative?

## Data

- **LFW** (Labeled Faces in the Wild): 13,233 public photos of 5,749 people, 1,680 of them with 2+ photos.
  Every photo against every other photo: 242,302 same-person pairs and 87.3 million different-person pairs.
  A face was found in all 13,233 photos, using the app's own detector (YuNet) and alignment.
- **Relatives inside LFW** (public, first-degree): 12 mother–child pairs (203 photo pairs, e.g. Queen Elizabeth II / Prince Charles,
  Goldie Hawn / Kate Hudson), 12 father–child pairs (7,219 photo pairs), 11 sibling pairs (7,434), and 3 identical-twin pairs.
  A dedicated kinship dataset (KinFaceW, FIW) could not be downloaded from this environment.
- LFW files 17 people under two spellings (e.g. *Felipe_De_Borbon* / *Prince_Felipe*); those are counted as the same person.
- Thresholds were also checked by calibrating on half the people and measuring on the other half ("held-out"); numbers below are
  for everyone, held-out results agree within 0.1–5 points (better for ArcFace, worse for SFace).

## Results (every photo searched against every other photo)

| Model at threshold | Precision | Recall | Mother–child matched | Father–child | Siblings | Identical twins |
|---|---|---|---|---|---|---|
| **SFace 0.363 (what 4.0 installs used)** | **72.1%** | 99.8% | **12.8%** | ~19% | ~76% | 100% |
| SFace 0.45 | 98.5% | 99.1% | 0.5% | 0.4% | 23.5% | 100% |
| SFace 0.50 | 99.8% | 97.6% | 0.5% | 0.1% | 4.3% | 100% |
| ArcFace 0.38 (previous default) | 99.92% | 99.84% | 0% | 0% | 1.2% | 100% |
| **ArcFace 0.40 (new default)** | **99.95%** | **99.78%** | **0%** | **0%** | 0.6% | 100% |
| ArcFace 0.45 | 99.97% | 99.44% | 0% | 0% | 0.07% | 80% |
| ArcFace 0.50 | 99.97% | 98.41% | 0% | 0% | 0.01% | 80% |
| Glint360K 0.45 | 99.78% | 99.79% | 1.0% | 0% | 6.0% | 100% |
| Glint360K 0.50 | 99.90% | 99.46% | 0% | 0% | 2.4% | 80% |

"Matched" = share of that relative's photo pairs that would appear as you. LFW 6,000-pair verification accuracy:
SFace 99.42%, ArcFace 99.87%, Glint360K 99.83%.

## Search features (ArcFace, threshold 0.40)

| Scenario | Precision | Recall |
|---|---|---|
| Search with 1 photo | 99.59% | 99.44% |
| Search with 3 photos, *Same person* (average similarity) | **99.92%** | 99.69% |
| Relatives' photos still shown after one *Not this person* click | 15 of 1,407 → **0** | |
| Low-quality pairs (blurry/tiny/turned): precision at 0.40 | 99.87% | |

With SFace the same click took relatives from 532 of 1,407 photos to 0, and a +0.08 stricter bar for low-quality faces raised precision
on weak pairs from 70% to 98%.

## What this means

- The "mother shows up as me" problem comes from **SFace**. Switching to ArcFace removes it on this data.
- 100% is not reachable in general: identical twins are indistinguishable to any face model, and a few sibling pairs
  (here the Williams sisters) stay close. For a library full of siblings use `FM_MATCH_THRESHOLD=0.45`–`0.50`.
- LFW photos are mostly sharp, front-facing press photos. Phone photos (night shots, beauty filters, children growing up)
  are harder, which is why the quality gate exists.
- Mirror averaging (`FM_FLIP`) and the larger Glint360K model did not help with relatives, so both are off by default.

## Reproduce

```bash
pip install opencv-python-headless onnxruntime numpy
# LFW: lfw.tgz and pairs.txt (sklearn's mirror: ndownloader.figshare.com/files/5976018 and /5976006)
python scripts/benchmark/embed.py lfw/ models/ lfw_emb.npz       # ~30 min for SFace + ArcFace on 4 cores (Glint adds ~2 h)
python scripts/benchmark/evaluate.py lfw_emb.npz pairs.txt report.json
python scripts/benchmark/family.py lfw_emb.npz family.json
```
Full outputs: `scripts/benchmark/report_lfw.json`, `scripts/benchmark/report_family.json`.
