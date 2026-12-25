# Deploying FaceMatch publicly

## 1. A server

| Library | CPU | RAM | Disk |
|---|---|---|---|
| Friends & family, ≤ 50k photos | 4 cores | 8 GB | your photos + ~5% |
| Hundreds of users, ~1M photos/videos | 8–16 cores | 16–32 GB | originals + ~10 GB database per million photos |

Indexing speed is roughly 6 photos/s and ~6× real-time video **per worker process** (more with fewer pixels), so 8 workers
index about a million 12-megapixel photos in six hours. Set `FM_WORKERS` (per container) or `--scale worker=N`.
Rule of thumb: API processes ≈ cores/2, worker processes ≈ the rest. Put the data folder on the biggest disk you have.

## 2. Configure

```bash
cp .env.example .env
```

Set at least: `FM_LOGIN=1` (people must sign in), `POSTGRES_PASSWORD` (long, random), `FM_DOMAIN`, `FM_SECURE_COOKIE=1`, `FM_TRUST_PROXY=1`,
`FM_SETUP_CODE` (any secret; required for creating the first admin so nobody can claim a fresh server),
`FM_DATA_PATH` (e.g. `/mnt/bigdisk/facematch`), `FM_QUOTA_GB`. Tune `PG_SHARED_BUFFERS` (~25% of RAM) and `PG_CACHE_SIZE` (~75%).

## 3. HTTPS with a real domain

Point your domain's DNS A/AAAA record at the server, open ports 80 and 443, then:

```bash
docker compose --profile https up -d --build
```

Caddy gets and renews the certificate automatically (see `deploy/Caddyfile`). Open `https://your-domain`, create the
admin account with your setup code, then decide in **Account → Server** whether anyone can sign up.

No domain? Run it at home and put it behind a tunnel (Cloudflare Tunnel, Tailscale) instead of opening ports.
The tunnel can point at `http://localhost:8000`, so `FM_BIND` can stay `127.0.0.1`; other devices on your own Wi-Fi need `FM_BIND=0.0.0.0`.

## 4. Operate

- **Backups:** the `pgdata` volume (`docker compose exec db pg_dump -U facematch facematch > backup.sql` nightly) **and** the data folder.
  Face vectors can be rebuilt from the files, so the files are the precious part.
- **Update:** `git pull && docker compose up -d --build`. The schema is additive; read CHANGELOG.md first.
- **Watch:** Account → Server shows queued/running/failed jobs and a *Retry failed jobs* button. `docker compose logs -f worker`.
- **Disk full:** uploads are refused when free space drops below `FM_MIN_FREE_GB`; nothing is corrupted.
- **Scale out:** run extra workers on another machine with the same `.env` (pointing `FM_DATABASE_URL` at the DB) and the same data volume mounted.
- **Legal:** fill in operator and contact details in `web/privacy.html`; face signatures are biometric data in many jurisdictions.
