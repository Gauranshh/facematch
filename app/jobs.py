"""A small durable job queue on PostgreSQL (FOR UPDATE SKIP LOCKED). Any number of workers can pull from it."""
from . import config


def enqueue(c, kind, media_id, priority=5, arg_start=None, arg_len=None):
    c.execute("INSERT INTO jobs(kind, media_id, priority, arg_start, arg_len) VALUES (%s,%s,%s,%s,%s)",
              (kind, media_id, priority, arg_start, arg_len))


def claim(c, worker):
    """Atomically take the next runnable job, or None."""
    with c.transaction():
        return c.execute(
            """UPDATE jobs SET status='running', worker=%s, locked_at=now(), attempts=attempts+1
               WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= now()
                           ORDER BY priority, id FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING *""", (worker,)).fetchone()


def heartbeat(c, job_id) -> bool:
    """False means the job (or its media) was deleted: stop working."""
    cur = c.execute("UPDATE jobs SET locked_at=now() WHERE id=%s AND status='running'", (job_id,))
    return cur.rowcount == 1


def done(c, job_id):
    c.execute("UPDATE jobs SET status='done', locked_at=NULL, error=NULL WHERE id=%s", (job_id,))


def fail(c, job, err):
    """Retry with back-off until the attempt budget is spent."""
    err = str(err)[:500]
    if job["attempts"] >= config.JOB_MAX_ATTEMPTS:
        c.execute("UPDATE jobs SET status='failed', error=%s, locked_at=NULL WHERE id=%s", (err, job["id"]))
        return True
    c.execute("""UPDATE jobs SET status='queued', error=%s, locked_at=NULL, worker=NULL,
                 run_after = now() + (%s * interval '1 second') WHERE id=%s""",
              (err, 15 * job["attempts"] ** 2, job["id"]))
    return False


def requeue_stale(c) -> int:
    """Jobs whose worker died (no heartbeat) go back in the queue."""
    cur = c.execute(
        """UPDATE jobs SET status = CASE WHEN attempts >= %s THEN 'failed' ELSE 'queued' END,
                  error='worker stopped', locked_at=NULL, worker=NULL
           WHERE status='running' AND locked_at < now() - (%s * interval '1 second')""",
        (config.JOB_MAX_ATTEMPTS, config.JOB_STALE_S))
    return cur.rowcount
