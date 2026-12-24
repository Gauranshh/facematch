CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
  id          bigserial PRIMARY KEY,
  username    text NOT NULL,
  pw_hash     text NOT NULL,
  role        text NOT NULL DEFAULT 'member',        -- admin | member
  quota_bytes bigint,                                 -- null = server default
  theme       text NOT NULL DEFAULT 'dusk',
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_username_ci ON users (lower(username));

CREATE TABLE IF NOT EXISTS sessions (
  token_hash text PRIMARY KEY,
  user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS rate_events (
  key text NOT NULL, at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS rate_events_key ON rate_events(key, at);

CREATE TABLE IF NOT EXISTS uploads (
  id         uuid PRIMARY KEY,
  user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  filename   text NOT NULL,
  size       bigint NOT NULL,
  rel_path   text,                                    -- folder path from the browser, for display only
  status     text NOT NULL DEFAULT 'open',            -- open | done
  media_id   bigint,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS uploads_user ON uploads(user_id, status);

CREATE TABLE IF NOT EXISTS media (
  id         bigserial PRIMARY KEY,
  user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind       text NOT NULL,                           -- photo | video
  name       text NOT NULL,
  rel_path   text,
  path       text NOT NULL,                           -- relative to DATA_DIR
  size       bigint NOT NULL,
  sha256     text,
  width      int, height int,
  duration_s real,
  taken_at   timestamptz,
  status     text NOT NULL DEFAULT 'queued',          -- queued | processing | done | failed | duplicate
  error      text,
  faces      int NOT NULL DEFAULT 0,
  has_thumb  boolean NOT NULL DEFAULT false,
  has_proxy  boolean NOT NULL DEFAULT false,
  segs_total int NOT NULL DEFAULT 0,
  segs_done  int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS media_user_order ON media(user_id, id DESC);
CREATE INDEX IF NOT EXISTS media_user_kind ON media(user_id, kind, id DESC);
CREATE INDEX IF NOT EXISTS media_user_status ON media(user_id, status);
CREATE INDEX IF NOT EXISTS media_user_sha ON media(user_id, sha256);

CREATE TABLE IF NOT EXISTS faces (
  id       bigserial PRIMARY KEY,
  user_id  bigint NOT NULL,
  media_id bigint NOT NULL REFERENCES media(id) ON DELETE CASCADE,
  ts_ms    int,                                       -- null for photos
  t_start  int,                                       -- appearance range (videos)
  t_end    int,
  x int, y int, w int, h int,
  score    real,
  emb      vector(__DIM__) NOT NULL
);
CREATE INDEX IF NOT EXISTS faces_media ON faces(media_id);
CREATE INDEX IF NOT EXISTS faces_user ON faces(user_id);
CREATE INDEX IF NOT EXISTS faces_emb ON faces USING hnsw (emb vector_cosine_ops);

ALTER TABLE faces ADD COLUMN IF NOT EXISTS eye_px real;                 -- quality signals (null = indexed before v4.1)
ALTER TABLE faces ADD COLUMN IF NOT EXISTS yaw real;
ALTER TABLE faces ADD COLUMN IF NOT EXISTS sharp real;
ALTER TABLE faces ADD COLUMN IF NOT EXISTS good boolean;

CREATE TABLE IF NOT EXISTS face_crops (
  face_id bigint PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  jpg     bytea NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
  id         bigserial PRIMARY KEY,
  kind       text NOT NULL,                           -- photo | video_probe | video_segment | video_proxy
  media_id   bigint NOT NULL REFERENCES media(id) ON DELETE CASCADE,
  arg_start  real, arg_len real,
  priority   int NOT NULL DEFAULT 5,
  status     text NOT NULL DEFAULT 'queued',          -- queued | running | done | failed
  attempts   int NOT NULL DEFAULT 0,
  worker     text,
  locked_at  timestamptz,
  run_after  timestamptz NOT NULL DEFAULT now(),
  error      text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_claim ON jobs(priority, id) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS jobs_running ON jobs(locked_at) WHERE status = 'running';
CREATE INDEX IF NOT EXISTS jobs_media ON jobs(media_id);

CREATE TABLE IF NOT EXISTS queries (                  -- faces picked out of search photos, short-lived
  id         uuid PRIMARY KEY,
  user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  embs       real[] NOT NULL,                         -- flattened, DIM floats per face
  expires_at timestamptz NOT NULL
);
ALTER TABLE queries ADD COLUMN IF NOT EXISTS srcs int[] NOT NULL DEFAULT '{}';        -- which uploaded photo each face came from
ALTER TABLE queries ADD COLUMN IF NOT EXISTS neg bigint[] NOT NULL DEFAULT '{}';      -- faces the user rejected ("not this person")
ALTER TABLE queries ADD COLUMN IF NOT EXISTS goods boolean[] NOT NULL DEFAULT '{}';   -- quality gate result per query face

CREATE TABLE IF NOT EXISTS settings (key text PRIMARY KEY, value text NOT NULL);
