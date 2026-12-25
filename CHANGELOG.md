# Changelog

## 4.3.0 - no login on your own PC
- A new install opens straight into the app, as one local owner, and only on the PC it runs on. *Account → Ask for a password* or
  `FM_LOGIN=1` turns the login on.
- **Updating:** installs that have accounts keep their login, photos and index. The port is now open to this PC only. If other devices
  on your network use your FaceMatch, add `FM_LOGIN=1` and `FM_BIND=0.0.0.0` to `.env` before you update.
- Without a login, requests from other devices, tunnels, other host names and other websites are refused.
- `app.import_folder` no longer needs `--user` when there is only one account.

## 4.2.0 - relatives no longer match as you
- Benchmarked on LFW (13,233 public photos, 5,749 people) plus 36 parent–child and sibling pairs found in it; see BENCHMARK.md.
  SFace at 0.363 (what 4.0 installs used): 72% precision, 13% of mother–child photo pairs matched.
  ArcFace at the new default 0.40: 99.95% precision, 99.8% recall, 0 mother/father–child matches.
- Quality gate: every face gets eye distance, head turn (yaw) and sharpness (Laplacian variance). Faces that fail must match
  `FM_LOWQ_EXTRA` more closely; the search photo shows "blurry / turned / small face" with a tip.
- "Same person" search with several photos now requires a high *average* similarity to them (fewer look-alikes).
- "Not this person" needs a clear margin (`FM_REJECT_MARGIN`); one click hid every remaining relative photo in the benchmark.
- Optional `FM_RECOGNIZER=glint` (Glint360K r100) and `FM_FLIP=1` (mirror averaging); neither helped on relatives, so both stay off.
- `scripts/benchmark/` reproduces every number.

## 4.1.0 - fewer false matches
- ArcFace (512-d) is now the default recognizer. On a labelled test set it found 38/38 same-person pairs with 0/262 different-person pairs wrongly matched (small, clean celebrity photos: real-world results will be lower).
- Multi-scale face detection: very large faces (selfies) and small faces are both found. Before, big faces in big photos could be missed completely.
- Search with several photos of one person (modes: any / all / same person), and "Not this person" on a wrong result hides it and similar faces.
- `python -m app.reindex` re-analyses the existing library after a model change (needed when upgrading from 4.0: embeddings changed from 128 to 512 numbers).
- `scripts/eval_pairs.py` and `scripts/stress_eval.py` measure accuracy on your own labelled data.
- Fixed the sign-up hint: the setup code is the `FM_SETUP_CODE` value in `.env`.

## 4.0.0
Rebuilt from scratch for shared, busy servers and for video.
- PostgreSQL + pgvector instead of SQLite; durable job queue (`FOR UPDATE SKIP LOCKED`) with any number of worker processes or machines.
- Face search inside videos: sampled frames, appearances merged into timeline segments, tap a timestamp to play from there.
  Long videos are split into segments that different workers process in parallel.
- Resumable chunked uploads (files of any size, survive dropped connections and page reloads), folder upload, duplicate detection.
- Exact search up to ~2 million faces per account (about 0.1 s per 300k faces); HNSW index beyond that.
- Phone-first installable app (PWA), six themes, admin panel, quotas, sign-up switch, account deletion.
- No data is migrated from earlier versions; a new install starts empty.
