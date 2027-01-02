import pytest
from merp import db, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def names(engine):
    with engine.connect() as c:
        return [r[0] for r in c.exec_driver_sql("SELECT name FROM schema_migrations ORDER BY name")]


def test_a_migration_runs_once_in_order_and_is_remembered(clean, tmp_path):
    (tmp_path / "010_first.sql").write_text("CREATE TABLE mig_a (id int);")
    (tmp_path / "020_second.sql").write_text("CREATE TABLE mig_b (id int); INSERT INTO mig_a VALUES (1);")
    (tmp_path / "notes.txt").write_text("not a migration")
    try:
        with clean.begin() as conn:
            assert db.apply_migrations(conn, tmp_path) == ["010_first.sql", "020_second.sql"]
        with clean.begin() as conn:
            assert db.apply_migrations(conn, tmp_path) == []                          # already done
        assert {"010_first.sql", "020_second.sql"} <= set(names(clean))
        (tmp_path / "030_third.sql").write_text("INSERT INTO mig_a VALUES (2);")
        with clean.begin() as conn:
            assert db.apply_migrations(conn, tmp_path) == ["030_third.sql"]            # only the new one
            assert conn.exec_driver_sql("SELECT COUNT(*) FROM mig_a").scalar() == 2
    finally:
        with clean.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS mig_a, mig_b")
            conn.exec_driver_sql("DELETE FROM schema_migrations WHERE name IN ('010_first.sql', '020_second.sql', '030_third.sql')")


def test_a_migration_that_fails_undoes_itself_and_is_not_remembered(clean, tmp_path):
    (tmp_path / "040_good.sql").write_text("CREATE TABLE mig_ok (id int);")
    (tmp_path / "050_bad.sql").write_text("CREATE TABLE mig_half (id int); SELECT 1/0;")
    with pytest.raises(Exception, match="division by zero"):
        with clean.begin() as conn:
            db.apply_migrations(conn, tmp_path)
    with clean.connect() as c:
        assert c.exec_driver_sql("SELECT to_regclass('mig_ok') IS NULL AND to_regclass('mig_half') IS NULL").scalar()      # nothing was left half done
    assert not any(n in names(clean) for n in ("040_good.sql", "050_bad.sql"))


def test_the_real_migrations_have_run_and_the_baseline_is_safe_to_run_again(clean):
    db.get_engine()
    with clean.begin() as conn:
        db.apply_migrations(conn)                                                      # (the test fixture emptied the table that remembers them)
        conn.exec_driver_sql((db.MIGRATIONS_DIR.parent / "schema.sql").read_text())
        assert db.apply_migrations(conn) == []
    assert [n for n in names(clean) if n[0] == "0"][:2] == ["002_time_entries.sql", "003_notifications.sql"]


def test_migration_002_starts_the_clocks_of_tasks_that_are_running_when_it_runs(clean):
    """What happens to a live database: tasks that are running and time already counted, before per-person time exists."""
    dept = f.department()
    ann, bob = f.employee("ann", dept=dept), f.employee("bob", dept=dept)
    job = f.job()
    running = f.task(job, dept, "running", assignees=[ann, bob])
    nobody = f.task(job, dept, "nobody assigned")
    done = f.task(job, dept, "done", assignees=[ann])
    paused = f.task(job, dept, "paused")
    for t in (running, nobody):
        db.run("UPDATE tasks SET status = 'in_progress', run_started_at = now() - interval '1 hour', worked_seconds = 600 WHERE id = :t", t=t)
    db.run("UPDATE tasks SET status = 'completed', worked_seconds = 7200 WHERE id = :t", t=done)
    db.run("UPDATE tasks SET status = 'paused', worked_seconds = 900 WHERE id = :t", t=paused)
    with clean.begin() as conn:                                                        # go back to the database as it was before the migration
        conn.exec_driver_sql("DROP TABLE time_entries; ALTER TABLE tasks DROP COLUMN legacy_seconds;")
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "002_time_entries.sql").read_text())
    legacy = {int(r.id): int(r.legacy_seconds) for r in db.df_fresh("SELECT id, legacy_seconds FROM tasks").itertuples()}
    assert legacy[running] in (4200, 4201) and legacy[done] == 7200 and legacy[paused] == 900         # worked time + the run so far, frozen
    entries = db.df_fresh("SELECT task_id, employee_id FROM time_entries WHERE ended_at IS NULL ORDER BY task_id, employee_id")
    got = sorted((int(r.task_id), None if str(r.employee_id) in ("nan", "None") else int(r.employee_id)) for r in entries.itertuples())
    assert got == sorted([(running, ann), (running, bob), (nobody, None)])             # the assigned people, or one unnamed person
    assert float(db.scalar(f"SELECT {services.MAN_HOURS_SQL} FROM tasks t WHERE t.id = :t", t=done)) == pytest.approx(2.0 * 1)        # unchanged for finished work
    assert float(db.scalar(f"SELECT {services.MAN_HOURS_SQL} FROM tasks t WHERE t.id = :t", t=running)) == pytest.approx(4200 / 3600 * 2, abs=0.01)
    assert db.scalar("SELECT COUNT(*) FROM time_entries") == 3


def test_migration_005_deletes_job_titles_and_numbers_the_scopes_that_already_exist(clean):
    """A live database before the change: jobs have a title, scopes have only a name and an order."""
    j1, j2 = f.job("J-1"), f.job("J-2", project="P2")
    with clean.begin() as conn:                                                        # go back to the old shape
        conn.exec_driver_sql("DROP INDEX IF EXISTS idx_scopes_job_number; ALTER TABLE scopes DROP COLUMN number; ALTER TABLE scopes RENAME COLUMN title TO name;"
                             "ALTER TABLE jobs ADD COLUMN title TEXT NOT NULL DEFAULT 'old title'")
        for job, seq, name in [(j1, 5, "Second made"), (j1, 2, "First made"), (j2, 1, "Other job")]:
            conn.exec_driver_sql(f"INSERT INTO scopes (job_id, sequence, name) VALUES ({job}, {seq}, '{name}')")
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "005_job_without_title_scope_number.sql").read_text())
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "005_job_without_title_scope_number.sql").read_text())     # running it again changes nothing
    assert db.scalar("SELECT COUNT(*) FROM information_schema.columns WHERE table_name = 'jobs' AND column_name = 'title'") == 0
    got = [(int(r.job_id), r.number, r.title) for r in db.df_fresh("SELECT job_id, number, title FROM scopes ORDER BY job_id, sequence").itertuples()]
    assert got == [(j1, "1", "First made"), (j1, "2", "Second made"), (j2, "1", "Other job")]        # numbered in the order they were made, per job


# Columns that point at another table and are left without an index on purpose: who did it (read one row at a time, never searched by) and tiny reference tables.
NOT_INDEXED = {c for c in ("created_by", "received_by", "voided_by", "completed_by", "added_by", "updated_by", "drawings.uploaded_by")} | {
    "raw_materials.type_id", "raw_materials.category_id", "raw_materials.substrate_id", "process_steps.department_id", "employees.department_id",
    "step_rules.step", "skids.step", "item_movements.step"}


def test_every_column_that_points_at_another_table_has_an_index_unless_it_is_left_out_on_purpose(clean):
    with clean.connect() as c:
        rows = c.exec_driver_sql("""
            SELECT con.conrelid::regclass::text, a.attname FROM pg_constraint con
            JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = con.conkey[1]
            WHERE con.contype = 'f' AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = con.conrelid AND i.indkey[0] = con.conkey[1])""").fetchall()
    missing = sorted(f"{t}.{col}" for t, col in rows if col not in NOT_INDEXED and f"{t}.{col}" not in NOT_INDEXED)
    assert not missing, "add an index (a new numbered migration) or list it in NOT_INDEXED with the reason: " + ", ".join(missing)
