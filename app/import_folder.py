"""Index photos and videos that already sit on the server (an external drive, a NAS share, a 2 TB archive)
without uploading them again.

    python -m app.import_folder --user alice /mnt/photos            # link in place (default, no extra disk space)
    python -m app.import_folder --user alice /mnt/photos --copy     # copy into FaceMatch storage instead

With the default link mode FaceMatch keeps a symlink to each original. The originals are never modified, and deleting a
file in the app removes only the link. Under Docker, mount the folder read-only into the api and worker containers
(FM_IMPORT_PATH in .env) and run this inside the api container, e.g.
    docker compose exec api python -m app.import_folder --user alice /import
"""
import argparse
import os
import shutil
import sys

from . import config, db, jobs, storage


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--user", help="account that will own the files (not needed when there is only one)")
    ap.add_argument("--copy", action="store_true", help="copy files instead of linking them")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    src_root = os.path.abspath(a.folder)
    if not os.path.isdir(src_root):
        sys.exit(f"{src_root} is not a folder")
    db.init_schema()
    storage.ensure_dirs()
    n = skipped = 0
    with db.conn() as c:
        if a.user:
            u = c.execute("SELECT id FROM users WHERE lower(username)=lower(%s)", (a.user,)).fetchone()
            if not u:
                sys.exit(f"No account called {a.user!r}. Create it in the app first.")
        else:
            rows = c.execute("SELECT id FROM users LIMIT 2").fetchall()
            if len(rows) != 1:
                sys.exit("Say whose files these are with --user NAME." if rows else "No account yet. Open FaceMatch once first.")
            u = rows[0]
        uid = u["id"]
        known = {(r["rel_path"] or "") + "/" + r["name"] + "|" + str(r["size"])
                 for r in c.execute("SELECT rel_path, name, size FROM media WHERE user_id=%s", (uid,)).fetchall()}
        for dirpath, dirs, files in os.walk(src_root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            rel_dir = os.path.relpath(dirpath, src_root)
            rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")
            for name in sorted(files):
                ext = os.path.splitext(name)[1].lower()
                kind = "photo" if ext in config.IMAGE_EXTS else "video" if ext in config.VIDEO_EXTS else None
                if not kind or name.startswith("."):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                if f"{rel_dir}/{name}|{size}" in known:
                    skipped += 1
                    continue
                if a.dry_run:
                    n += 1
                    continue
                with c.transaction():
                    m = c.execute("INSERT INTO media(user_id, kind, name, rel_path, path, size) VALUES (%s,%s,%s,%s,'',%s) RETURNING id",
                                  (uid, kind, name, rel_dir or None, size)).fetchone()
                    rel = storage.media_rel(uid, m["id"], ext)
                    dst = storage.abspath(rel)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if a.copy:
                        shutil.copy2(full, dst)
                    else:
                        os.symlink(full, dst)
                    c.execute("UPDATE media SET path=%s WHERE id=%s", (rel, m["id"]))
                    jobs.enqueue(c, "photo" if kind == "photo" else "video_probe", m["id"], priority=6)
                n += 1
                if n % 1000 == 0:
                    print(f"  {n} queued…", flush=True)
    print(f"{'Would queue' if a.dry_run else 'Queued'} {n} files for indexing ({skipped} already known). Progress shows in the app.")


if __name__ == "__main__":
    main()
