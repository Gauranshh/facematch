# FaceMatch 4

Private face search for **photos and videos**. Add a photo of a person and FaceMatch finds every photo they appear in
and every video they appear in, with the exact moments on a timeline. Built for shared, busy servers: many accounts,
very large libraries, files of any size.

**Created by [Gauransh Bhartia](https://github.com/Gauranshh).** Free to use, share and change under the AGPL-3.0, as long as
this credit stays (see [Licence and credit](#licence-and-credit)).

[![CI](https://github.com/Gauranshh/facematch/actions/workflows/ci.yml/badge.svg)](https://github.com/Gauranshh/facematch/actions)

## What it does

- **Photos and videos.** Faces are found in photos (JPG, PNG, HEIC, WebP, TIFF…) and inside videos (MP4, MOV, MKV, AVI, WebM…).
  A video result shows *when* the person is on screen; tap a timestamp to play from there.
- **Any size.** Uploads are chunked and resumable: a 50 GB video survives a dropped connection or a closed tab.
  Whole folders can be uploaded, and an existing archive (external drive, NAS) can be indexed **in place** without copying.
- **Busy servers.** PostgreSQL + pgvector, a durable job queue, and as many indexing workers as you have CPU cores.
  Uploads and searches stay fast while indexing runs in the background.
- **No login on your own PC**, or many people: sign-up, per-account private libraries, storage quotas, an admin panel, full account deletion.
- **Phone-first.** Installable app (PWA), bottom tab bar, camera/selfie search, six themes.
- **Private.** Nothing leaves your server. Accounts cannot see each other's files.

## Run it (5 minutes)

You need [Git](https://git-scm.com/downloads) and [Docker](https://docs.docker.com/get-docker/) (Docker Desktop on Windows/macOS, and it must be running).
The first build downloads the tools and face models and needs about 5 GB of free disk space.

```bash
git clone https://github.com/Gauranshh/facematch.git
cd facematch
cp .env.example .env          # Windows PowerShell: copy .env.example .env
# edit .env: set POSTGRES_PASSWORD, and FM_DATA_PATH if files should live on another drive
docker compose up -d --build
```

Open <http://localhost:8000>. It opens straight away, with no login, and only on this PC.
More indexing power: `docker compose up -d --scale worker=4`. A public HTTPS site: see **[DEPLOY.md](DEPLOY.md)**.

Index photos you already have on the server (no re-upload):

```bash
# in .env:  FM_IMPORT_PATH=D:/Photos     (or /mnt/archive)   then:  docker compose up -d
docker compose exec api python -m app.import_folder /import      # with several accounts add: --user NAME
```

## Who can open it

| You want | In `.env` | What happens |
|---|---|---|
| Just you, on your own PC (default) | nothing | No login. Only this PC can connect, at `localhost`. |
| A password on your own PC | nothing | Press **Account → Ask for a password**. |
| Family or friends on your Wi-Fi | `FM_LOGIN=1` and `FM_BIND=0.0.0.0` | Everyone signs in to their own private library. |
| A public site or a tunnel | `FM_LOGIN=1`, then see [DEPLOY.md](DEPLOY.md) | Same, over HTTPS. |

Run `docker compose up -d` after changing `.env`. If you already used FaceMatch without a login, press **Ask for a password**
*before* you share it, so that your library has one.

Without a login, FaceMatch refuses anything that isn't its own page on this PC: other devices, tunnels, and other websites open
in your browser. Anyone who can use your PC can see the library. An install that already has accounts keeps asking for the login
after an update, and one with several accounts can never be opened without it.

## How it works

```
 browser / phone app ──HTTPS──▶  api (FastAPI, N processes)  ──▶  PostgreSQL + pgvector
        │  chunked, resumable          │  streams to disk             users · media · faces (vectors) · job queue
        │  uploads (8 MB pieces)       ▼                                      ▲
        │                         data volume                                  │ claims jobs (SKIP LOCKED)
        └─ search: photo ─▶ face ─▶ vector search ◀──── workers (N processes, any machine) ── ffmpeg · YuNet · ArcFace
```

1. **Upload** pieces are appended to a temp file and moved into place atomically. Duplicates (same bytes) are skipped.
2. **Photos:** decode (fast reduced-size JPEG decode), detect faces (YuNet), embed each face (ArcFace, 512-d; faces are looked for at several image sizes so both tiny and very large faces are found), store the vector.
3. **Videos:** probe with ffprobe, split long videos into segments (default 10 min) that different workers process in parallel.
   Frames are sampled (default 1 per second); the same face across consecutive frames is merged into one *appearance*
   with start and end times, and a few representative faces per appearance are stored.
4. **Search:** the query photo's face becomes a vector; PostgreSQL finds the closest stored faces. Up to about 2 million
   faces per account the scan is *exact* (nothing missed, ~0.1 s per 300k faces); beyond that it switches to an HNSW index.
5. Videos that browsers can't play (HEVC, AVI, MKV…) get a background H.264 copy for the in-app player; the original stays untouched.

## Measured on this code

| What | Result |
|---|---|
| 40 accounts uploading simultaneously | all succeeded, upload p95 0.6 s, library listing p50 75 ms |
| 3 GB upload | 110 MB/s, API memory flat (streamed) |
| 10-min 720p video, 4 worker processes | indexed in 23 s (~26× real time); all 10 appearances at the right timestamps |
| Photo indexing | ~11 photos/s per process at ~1000 px, ~6/s per process at 12 MP |
| Search, one account, 300k faces (exact) | 86 ms |
| Database size | ≈ 1.4 KB per face (vector + index) plus a ~3 KB thumbnail crop |

Numbers come from a 16-core test machine; your hardware will differ. `pytest` runs 59 tests (no-login mode, indexing, video timestamps,
resumable upload, isolation between accounts, quotas, throttling, corrupt files, account deletion, folder import).

## Honest limits

- Recognition quality is that of the ArcFace model. Measured on 13,233 public photos (LFW, 5,749 people) at the default
  threshold 0.40: **99.95% precision, 99.8% recall, and no mother/father–child false matches** (see [BENCHMARK.md](BENCHMARK.md)).
  That is not 100%: identical twins are indistinguishable to any face model, and some siblings stay close
  (0.6% of sibling photo pairs at 0.40; none at 0.50). Real phone photos are harder than LFW.
- **Relatives showing up as you?** Make sure `.env` says `FM_RECOGNIZER=arcface` (SFace confuses relatives: 72% precision,
  13% of mother–child pairs matched), then `docker compose exec api python -m app.reindex`. Search with 2–3 sharp, front-facing
  photos of yourself in *Same person* mode, press *Not this person* once on a relative's photo (hid every remaining relative photo
  in the benchmark), or set `FM_MATCH_THRESHOLD=0.45`–`0.50`.
- Blurry, beauty-filtered, tiny or turned faces carry less detail; they are flagged when indexed and must match more
  closely (`FM_LOWQ_EXTRA`). `FM_RECOGNIZER=sface` is 3–6x faster but makes far more false matches; `glint` is 4x slower and
  was *worse* on relatives in our test.
- Videos are sampled (1 frame/s by default): appearances shorter than about a second can be missed. `FM_VIDEO_FPS=2` doubles coverage and time.
- One server holds the files. Spread *compute* with more workers/machines (they need the same data volume, e.g. NFS); S3-style object storage is not built in.
- Face data is biometric data. Check the law where you and your users live, fill in `web/privacy.html`, and read [SECURITY.md](SECURITY.md).

## Develop

```bash
pip install -r requirements-dev.txt
python -m app.models                      # downloads the face models
export FM_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres   # a Postgres with pgvector
pytest
```

Layout: `app/` (API, workers, face + video code, schema) · `web/` (the app, plain JS modules, no build step) · `tests/` · `deploy/`.

## Licence and credit

© 2026 **Gauransh Bhartia**. FaceMatch's code is licensed under the [GNU AGPL v3](LICENSE) with the attribution terms in [NOTICE](NOTICE):

- You may use, share and change it, including commercially.
- Keep the copyright notices, the NOTICE file and the "FaceMatch, created by Gauransh Bhartia" line in the app.
- If you share it, or run a changed version for other people over a network, offer them your source code under the same licence.

The face models are **not** covered by this licence. The default one (ArcFace, from InsightFace) is for **non-commercial research use only**;
for commercial use see [THIRD_PARTY.md](THIRD_PARTY.md).
