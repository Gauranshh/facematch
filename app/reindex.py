"""Re-analyse every photo and video already in the library, without uploading anything again.

Use it after changing the face model (FM_RECOGNIZER) or any detection setting (FM_MIN_FACE_PX, FM_VIDEO_FPS, ...):

    docker compose exec api python -m app.reindex

Files are untouched. All face signatures are deleted and every file is queued again; the workers rebuild them
(progress shows in the app's header). Search results fill in again as files finish.
"""
import argparse

from . import config, db, jobs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    a = ap.parse_args(argv)
    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM media WHERE status <> 'duplicate'").fetchone()["n"]
        dim = c.execute("SELECT atttypmod FROM pg_attribute WHERE attrelid='faces'::regclass AND attname='emb'").fetchone()["atttypmod"]
        print(f"{n} files will be analysed again with {config.RECOGNIZER} ({config.EMB_DIM}-d). "
              f"The database currently holds {dim}-d signatures.")
        if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
            print("Nothing changed.")
            return
        with c.transaction():
            c.execute("DELETE FROM jobs")
            c.execute("TRUNCATE faces CASCADE")
            c.execute("DELETE FROM queries")
            if dim != config.EMB_DIM:
                c.execute("DROP INDEX IF EXISTS faces_emb")
                c.execute(f"ALTER TABLE faces ALTER COLUMN emb TYPE vector({config.EMB_DIM})")
                c.execute("CREATE INDEX faces_emb ON faces USING hnsw (emb vector_cosine_ops)")
            c.execute("UPDATE media SET status='queued', error=NULL, faces=0, segs_done=0, segs_total=0 WHERE status <> 'duplicate'")
            for m in c.execute("SELECT id, kind FROM media WHERE status = 'queued' ORDER BY id").fetchall():
                jobs.enqueue(c, "photo" if m["kind"] == "photo" else "video_probe", m["id"], priority=7)
    print("Queued. Make sure the worker containers were restarted with the new settings:  docker compose up -d --force-recreate api worker")


if __name__ == "__main__":
    main()
