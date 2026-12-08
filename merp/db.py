"""Database access (Neon / PostgreSQL via SQLAlchemy)."""
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, event, text


def _database_url() -> str:
    url = None
    try:
        url = st.secrets["database"]["url"]
    except Exception:
        pass
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        st.error(
            "No database configured. Add `[database] url = \"postgresql://...\"` to "
            "`.streamlit/secrets.toml` (see `secrets.toml.example`) or set DATABASE_URL."
        )
        st.stop()
    # Use the psycopg v3 driver.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


READ_TTL = 5      # seconds; opening a page runs the script twice (a click, then the page itself), the second run reuses the reads


def _freeze(v):
    return tuple(v) if isinstance(v, list) else v         # a list in a query (ANY(:ids)) has to be hashable to be part of the cache key


@st.cache_data(ttl=READ_TTL, show_spinner=False)
def _cached_df(sql: str, params: tuple) -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params={k: list(v) if isinstance(v, tuple) else v for k, v in params})


@st.cache_resource(show_spinner="Connecting to database…")
def get_engine():
    # Neon suspends idle compute: pre-ping + recycle avoids stale connections.
    engine = create_engine(_database_url(), pool_pre_ping=True, pool_recycle=300)

    @event.listens_for(engine, "after_cursor_execute")
    def _writes_drop_reads(conn, cursor, statement, parameters, context, executemany):
        # any statement that is not a plain read (services write through get_engine().begin() too) drops the cached reads
        if not statement.lstrip().upper().startswith(("SELECT", "WITH", "SHOW", "SET ", "BEGIN", "COMMIT", "ROLLBACK")):
            _cached_df.clear()
    schema = (Path(__file__).parent / "schema.sql").read_text()
    with engine.begin() as conn:
        conn.exec_driver_sql(f"SELECT pg_advisory_xact_lock({INIT_LOCK})")      # two copies of the app starting together set up one after the other
        conn.exec_driver_sql(schema)
        apply_migrations(conn)
    return engine


INIT_LOCK = 727002
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def apply_migrations(conn, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Run every NNN_name.sql of the folder that has not run yet, in order, once each (recorded in schema_migrations), in the caller's transaction:
    a migration that fails undoes itself and the app does not start on a half-changed database. schema.sql is the baseline (safe to run again at
    every start); every change after it is a new numbered file here, never an edit of one that has run. Returns the names that ran."""
    conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
    done = {r[0] for r in conn.exec_driver_sql("SELECT name FROM schema_migrations")}
    ran = []
    for f in sorted(directory.glob("[0-9][0-9][0-9]_*.sql")):
        if f.name not in done:
            conn.exec_driver_sql(f.read_text())
            conn.execute(text("INSERT INTO schema_migrations (name) VALUES (:n)"), {"n": f.name})
            ran.append(f.name)
    return ran


def df_fresh(sql: str, **params) -> pd.DataFrame:
    """A read that is never kept: for security checks (who is signed in, and as what) and anything that must be exact."""
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


def df(sql: str, **params) -> pd.DataFrame:
    """A read. Reused for a few seconds (and dropped by any write), except where the query uses now(), which must stay exact (timers)."""
    if "now()" in sql.lower():
        return df_fresh(sql, **params)
    return _cached_df(sql, tuple(sorted((k, _freeze(v)) for k, v in params.items()))).copy()


def run(sql: str, **params) -> None:
    with get_engine().begin() as conn:
        conn.execute(text(sql), params)


def scalar(sql: str, **params):
    """Execute (read or write with RETURNING) and return the first column of the first row."""
    with get_engine().begin() as conn:
        return conn.execute(text(sql), params).scalar()


def one(sql: str, **params) -> dict | None:
    """Execute (read or write with RETURNING) in its own transaction and return the first row as a dict, or None."""
    with get_engine().begin() as conn:
        row = conn.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)
