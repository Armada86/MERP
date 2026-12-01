"""Database access (Neon / PostgreSQL via SQLAlchemy)."""
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text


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


@st.cache_resource(show_spinner="Connecting to database…")
def get_engine():
    # Neon suspends idle compute: pre-ping + recycle avoids stale connections.
    engine = create_engine(_database_url(), pool_pre_ping=True, pool_recycle=300)
    schema = (Path(__file__).parent / "schema.sql").read_text()
    with engine.begin() as conn:
        conn.exec_driver_sql(schema)
    return engine


def df(sql: str, **params) -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


def run(sql: str, **params) -> None:
    with get_engine().begin() as conn:
        conn.execute(text(sql), params)


def scalar(sql: str, **params):
    """Execute (read or write with RETURNING) and return the first column of the first row."""
    with get_engine().begin() as conn:
        return conn.execute(text(sql), params).scalar()
