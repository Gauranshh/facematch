"""PostgreSQL access: one pool per process, schema created on first start."""
import threading
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool = None
_lock = threading.Lock()


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        with _lock:
            if _pool is None:
                p = ConnectionPool(
                    config.DATABASE_URL, min_size=1, max_size=config.DB_POOL,
                    kwargs={"row_factory": dict_row, "autocommit": True}, open=False,
                    configure=_configure, check=ConnectionPool.check_connection, max_lifetime=1800,
                )
                p.open(wait=True, timeout=30)
                _pool = p
    return _pool


def _configure(conn):
    from pgvector.psycopg import register_vector
    register_vector(conn)


def conn():
    """Context manager yielding an autocommit connection. Use conn.transaction() for atomic blocks."""
    return pool().connection()


def close():
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def init_schema():
    """Idempotent. Safe to call from every process at startup (guarded by an advisory lock)."""
    sql = (Path(__file__).parent / "schema.sql").read_text().replace("__DIM__", str(config.EMB_DIM))
    # the vector extension must exist before the pool registers the type
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(727274)")
        try:
            c.execute(sql)
            row = c.execute("SELECT atttypmod FROM pg_attribute WHERE attrelid='faces'::regclass AND attname='emb'").fetchone()
            if row and row[0] != config.EMB_DIM:
                raise RuntimeError(
                    f"Database was created for {row[0]}-d embeddings but FM_RECOGNIZER={config.RECOGNIZER} needs {config.EMB_DIM}-d. "
                    "Use a new database (or the original recognizer).")
        finally:
            c.execute("SELECT pg_advisory_unlock(727274)")


def vector_version() -> tuple:
    with conn() as c:
        v = c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()["extversion"]
    return tuple(int(x) for x in v.split(".")[:2])
