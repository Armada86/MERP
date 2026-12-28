"""How the app talks to the database: reads cost one round trip, and a connection that died while idle is replaced instead of failing."""
import pytest
from sqlalchemy import text

from merp import db

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture(autouse=True)
def _fresh_pool_afterwards():
    yield
    db.get_engine().dispose()                    # these tests kill connections: the next test must not inherit dead ones


def _kill_the_apps_connections():
    """Close every pooled connection from the server side, as Neon does with idle ones (the killer is a separate connection, not one of the app's)."""
    import os

    import psycopg
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as killer:
        killer.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")


def test_a_read_runs_in_autocommit_so_it_needs_no_begin_and_no_rollback():
    seen = []
    with db.read_connection() as conn:
        raw = conn.connection.dbapi_connection
        seen.append(raw.autocommit)
        assert conn.execute(text("SELECT 1")).scalar() == 1
    assert seen == [True]
    with db.get_engine().connect() as conn:                       # the pooled connection goes back to normal: a write still gets a transaction
        assert conn.connection.dbapi_connection.autocommit is False


def test_a_write_is_still_one_transaction_that_rolls_back_as_a_whole():
    dept = db.scalar("INSERT INTO departments (name) VALUES ('Weld') RETURNING id")
    with pytest.raises(RuntimeError):
        with db.get_engine().begin() as conn:
            conn.execute(text("UPDATE departments SET name = 'Changed' WHERE id = :i"), {"i": dept})
            raise RuntimeError("stop")
    assert db.df_fresh("SELECT name FROM departments WHERE id = :i", i=dept).iloc[0, 0] == "Weld"


def test_a_connection_that_was_closed_by_the_server_while_idle_is_replaced_not_used(monkeypatch):
    assert db.df_fresh("SELECT 1 AS x").iloc[0, 0] == 1           # a pooled connection now exists
    _kill_the_apps_connections()                                   # Neon suspends idle compute, or the network drops: the pooled connection is dead
    monkeypatch.setattr(db, "PING_AFTER", -1)                      # as if it had sat unused for a while
    assert db.df_fresh("SELECT 2 AS x").iloc[0, 0] == 2            # replaced at checkout, no error reaches the caller
    assert db.df("SELECT 3 AS x").iloc[0, 0] == 3


def test_a_connection_used_a_moment_ago_is_not_tested_again():
    pings = []
    eng = db.get_engine()
    db.df_fresh("SELECT 1")
    orig = eng.dialect.do_ping
    eng.dialect.do_ping = lambda c: (pings.append(1), orig(c))[1]   # the dialect object is shared: put it back afterwards
    try:
        for _ in range(5):
            db.df_fresh("SELECT 1")
    finally:
        eng.dialect.do_ping = orig
    assert pings == []                                             # 5 reads in a row: not one extra "SELECT 1" to the server


def test_the_version_poll_and_read_scalar_use_the_one_trip_read():
    from merp import live
    assert live.current_version() >= 0
    assert db.read_scalar("SELECT 41 + 1") == 42
    db.run("UPDATE app_state SET version = version + 1 WHERE id = 1")
    before = live.current_version()
    db.run("UPDATE app_state SET version = version + 1 WHERE id = 1")
    assert live.current_version() == before + 1                    # always fresh, never kept


def test_a_read_whose_connection_died_a_moment_after_its_last_use_is_run_again_on_a_fresh_one():
    assert db.df_fresh("SELECT 1 AS x").iloc[0, 0] == 1            # used just now, so the idle check will not test it (PING_AFTER is 5 s)
    _kill_the_apps_connections()
    assert db.df_fresh("SELECT 2 AS x").iloc[0, 0] == 2
    _kill_the_apps_connections()
    assert db.read_scalar("SELECT 3") == 3
    _kill_the_apps_connections()
    assert db.df("SELECT 4 AS x").iloc[0, 0] == 4


def test_a_real_error_in_a_read_is_not_hidden_by_the_retry():
    with pytest.raises(Exception, match="no_such_table"):
        db.df_fresh("SELECT * FROM no_such_table")
    with pytest.raises(Exception, match="no_such_table"):
        db.read_scalar("SELECT 1 FROM no_such_table")
