"""Detect + align every LFW image the same way FaceMatch does, then embed with several models and record quality signals.
Usage: python embed.py LFW_DIR MODELS_DIR OUT.npz"""
import sys, os, time
from pathlib import Path
import numpy as np, cv2, onnxruntime as ort

lfw, mdir, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
det = cv2.FaceDetectorYN.create(str(mdir / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.6, 0.3, 5000)
sf = cv2.FaceRecognizerSF.create(str(mdir / "face_recognition_sface_2021dec.onnx"), "")
so = ort.SessionOptions(); so.intra_op_num_threads = os.cpu_count()
sess = {k: ort.InferenceSession(str(mdir / f), so, providers=["CPUExecutionProvider"])
        for k, f in (("arcface", "w600k_r50.onnx"), ("glint", "glintr100.onnx")) if (mdir / f).exists()}

paths = sorted(lfw.glob("*/*.jpg"))
names, files, crops, quals, found = [], [], [], [], []
t0 = time.time()
for i, p in enumerate(paths):
    img = cv2.imread(str(p))
    H, W = img.shape[:2]
    det.setInputSize((W, H))
    _, rows = det.detect(img)
    ok = rows is not None and len(rows) > 0
    if not ok:                                   # fallback: LFW faces are centred; use a fixed central box so every image has a vector
        row = None
    else:                                        # the face whose centre is nearest the image centre (LFW labels that one)
        c = np.array([W / 2, H / 2])
        row = min(rows, key=lambda r: np.linalg.norm(r[:2] + r[2:4] / 2 - c))
    if row is None:
        crop = cv2.resize(img[70:180, 70:180], (112, 112))
        q = [0, 0, 0, 0, 0, 0]
    else:
        crop = sf.alignCrop(img, row)
        lm = row[4:14].reshape(5, 2)              # right eye, left eye, nose, right mouth, left mouth
        eye_d = float(np.linalg.norm(lm[1] - lm[0]))
        mid = (lm[0] + lm[1]) / 2
        yaw = float((lm[2, 0] - mid[0]) / max(eye_d, 1e-6))          # 0 frontal, ±0.5 strong profile
        roll = float(np.degrees(np.arctan2(lm[1, 1] - lm[0, 1], lm[1, 0] - lm[0, 0])))
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
        q = [float(row[-1]), float(min(row[2], row[3])), eye_d, yaw, roll, sharp]
    names.append(p.parent.name); files.append(p.name); crops.append(crop); quals.append(q); found.append(ok)
    if i % 2000 == 0:
        print(i, len(paths), f"{time.time()-t0:.0f}s", flush=True)

crops = np.stack(crops)


def sface(batch):
    return np.stack([sf.feature(c).reshape(-1) for c in batch])


def onnx(key, batch):
    s = sess[key]
    x = ((batch[:, :, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(0, 3, 1, 2)
    return s.run(None, {s.get_inputs()[0].name: x})[0]


emb = {}
for key in ["sface"] + list(sess):
    for flip in (0, 1):
        res = []
        for b in range(0, len(crops), 64):
            batch = crops[b:b + 64]
            if flip:
                batch = batch[:, :, ::-1]
            batch = np.ascontiguousarray(batch)
            res.append(sface(batch) if key == "sface" else onnx(key, batch))
        emb[f"{key}{'_flip' if flip else ''}"] = np.concatenate(res).astype(np.float32)
        print(key, flip, f"{time.time()-t0:.0f}s", flush=True)
np.savez(out, names=np.array(names), files=np.array(files), quals=np.array(quals, dtype=np.float32), found=np.array(found), **emb)
print("done", len(names), "no-face:", len(found) - sum(found))
