"""Tests run against a real PostgreSQL (the app is SQL all the way down). Point TEST_DATABASE_URL at an empty database whose name ends in _test;
every table in it is emptied before each test. Without the variable the database tests are skipped."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

URL = os.environ.get("TEST_DATABASE_URL")
if URL:
    assert URL.split("?")[0].rstrip("/").endswith("_test"), "TEST_DATABASE_URL must name a database that ends in _test (its tables are emptied)"
    os.environ["DATABASE_URL"] = URL

needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")

from merp import db  # noqa: E402  (after DATABASE_URL is set)

import re  # noqa: E402

_MIG = Path(__file__).resolve().parent.parent / "merp" / "migrations"
_STEP_SEED = " ".join(re.search(r"INSERT INTO process_steps.*?;", (_MIG / n).read_text(), re.S).group(0) for n in ("010_process_steps.sql", "011_task_generator.sql"))

_ROLE_SEED = "UPDATE process_steps SET role = CASE letter WHEN 'C' THEN 'roll' WHEN 'K' THEN 'brake' WHEN 'N' THEN 'assembly' END WHERE letter IN ('C', 'K', 'N');"

_WIPE = """
DO $$ DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE 'TRUNCATE TABLE ' || quote_ident(r.tablename) || ' RESTART IDENTITY CASCADE';
  END LOOP;
END $$;
"""


@pytest.fixture
def clean():
    """An empty database (schema in place) for one test."""
    if not URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    engine = db.get_engine()                      # creates the schema on first use
    with engine.begin() as conn:
        conn.exec_driver_sql(_WIPE)
        conn.exec_driver_sql("INSERT INTO app_state (id) VALUES (1) ON CONFLICT DO NOTHING")
        conn.exec_driver_sql(_STEP_SEED + " " + _ROLE_SEED)               # the steps (and what C, K and N are for) come with the app, not with a test
    db._cached_df.clear()
    yield engine
    db._cached_df.clear()
