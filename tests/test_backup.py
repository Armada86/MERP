"""The backup file and the way back from it: a round trip must give the database back exactly as it was."""
import io
import json
import zipfile

import pytest

from merp import auth, backup, db, items, notifications, services
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")

TABLES = ["audit_log", "customers", "departments", "employee_departments", "employees", "item_components", "item_movements", "item_steps", "jobs", "material_lots",
          "notifications", "process_steps", "projects", "raw_materials", "scope_items", "scopes", "skid_items", "skids", "step_rules", "stock_movements",
          "task_assignments", "task_items", "task_materials", "task_prerequisites", "tasks", "time_entries"]


def _fingerprint() -> dict:
    """Every row of every table (but the masked password and the sign-in sessions) as text, in a fixed order: equal fingerprints = equal data."""
    out = {}
    for t in TABLES:
        cols = [c for c in db.df_fresh("SELECT column_name FROM information_schema.columns WHERE table_name = :t ORDER BY ordinal_position", t=t)["column_name"]
                if (t, c) != ("employees", "password_hash")]
        rows = db.df_fresh(f"SELECT {', '.join(chr(34) + c + chr(34) for c in cols)} FROM {t}")
        out[t] = sorted(json.dumps([None if x is None or x != x else str(x) for x in r], sort_keys=True) for r in rows.itertuples(index=False))
    return out


def _busy_shop():
    """Enough of everything: people, a lot taken from, parts counted through to a label, a notification, text with commas, quotes and a line break."""
    x = _plant()
    admin = f.employee("ada", "admin")
    op = f.employee("omar", "operator", dept=x["dept"])
    m = f.material('Steel, "316" plate')
    lot = services.receive_lot(m, 40, "Acme, Inc.", "PO-1\nsecond line", "a note, with a comma", admin)
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 4, op)
    items.record(x["cut"], x["p2"], "scrap", 1, op)
    services.save_skid(x["cut"], x["job"], "P1 x4", admin)
    db.run("UPDATE jobs SET description = :d WHERE id = :j", d='He said "go", then left,\nnew line', j=x["job"])
    db.run("UPDATE raw_materials SET stock_qty = stock_qty WHERE id = :m", m=m)
    notifications.sync_throttled("2099-01-01")
    return x, admin, lot


def test_a_backup_holds_every_table_with_its_row_counts_and_no_password_or_session():
    x, admin, lot = _busy_shop()
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) VALUES ('abc', :e, now() + interval '1 day')", e=admin)
    data, manifest = backup.export()
    z = zipfile.ZipFile(io.BytesIO(data))
    assert manifest["app"] == "MERP" and "login_sessions" not in manifest["tables"] and "schema_migrations" not in manifest["tables"]
    assert set(TABLES) <= set(manifest["tables"])
    for t, info in manifest["tables"].items():
        assert info["rows"] == db.scalar(f"SELECT COUNT(*) FROM {t}")
        assert z.read(f"{t}.csv").decode().splitlines()[0].replace('"', "").split(",") == info["columns"]
    text = b"".join(z.read(n) for n in z.namelist()).decode()
    assert "$2b$" not in text and "!not-in-backup" in text and "abc" not in z.namelist()          # (a bcrypt hash starts $2b$)
    assert manifest["not_in_backup"]["columns"] == ["employees.password_hash"] and isinstance(manifest["migrations"], list)


def test_restoring_a_backup_gives_the_database_back_exactly_as_it_was():
    x, admin, lot = _busy_shop()
    before = _fingerprint()
    empty = [t for t in ('tasks', 'item_movements', 'skids', 'skid_items', 'material_lots', 'stock_movements', 'scope_items', 'item_components', 'audit_log', 'employees') if not before[t]]
    assert not empty, empty                                                         # (the data is rich enough to mean something)
    data, _ = backup.export()
    services.delete_job(x["job"], by=admin)                                       # the disaster: a job erased
    db.run("UPDATE raw_materials SET name = 'changed'")
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) VALUES ('abc', :e, now() + interval '1 day')", e=admin)
    assert _fingerprint() != before
    loaded = backup.restore(db.get_engine(), data, replace_everything=True)
    assert _fingerprint() == before
    assert loaded["tasks"] == len(before["tasks"]) and db.scalar("SELECT COUNT(*) FROM login_sessions") == 0       # everybody is signed out
    assert db.scalar("SELECT description FROM jobs WHERE id = :j", j=x["job"]) == 'He said "go", then left,\nnew line'
    assert db.scalar("SELECT note FROM material_lots WHERE id = :l", l=lot["id"]) == "a note, with a comma"
    # the ledger still adds up and the id counters are past the restored rows, so new work does not clash with old
    assert services.stock_mismatches().empty
    new_job = f.job("J-NEW")
    assert new_job > x["job"]
    assert services.add_scope(new_job, "9", "After restore") > 0


def test_after_a_restore_accounts_have_no_password_until_one_is_set_and_the_marker_never_logs_anyone_in():
    _busy_shop()
    data, _ = backup.export()
    backup.restore(db.get_engine(), data, replace_everything=True)
    assert db.scalar("SELECT password_hash FROM employees WHERE username = 'ada'") == "!not-in-backup"
    assert auth.verify_password("!not-in-backup", "!not-in-backup") is False and auth.verify_password("correct horse", "!not-in-backup") is False
    uid = db.scalar("SELECT id FROM employees WHERE username = 'ada'")
    auth.set_password(uid, "a brand new password", must_change=True)
    assert auth.verify_password("a brand new password", db.scalar("SELECT password_hash FROM employees WHERE id = :i", i=uid))


def test_a_restore_that_cannot_be_trusted_changes_nothing_and_says_why():
    x, admin, _ = _busy_shop()
    before = _fingerprint()
    data, manifest = backup.export()
    with pytest.raises(ValueError, match="deletes everything"):
        backup.restore(db.get_engine(), data)
    with pytest.raises(ValueError, match="not a MERP backup"):
        backup.restore(db.get_engine(), b"not a zip", replace_everything=True)
    newer = dict(manifest, migrations=manifest["migrations"] + ["999_from_the_future.sql"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in zipfile.ZipFile(io.BytesIO(data)).namelist():
            z.writestr(n, json.dumps(newer) if n == "manifest.json" else zipfile.ZipFile(io.BytesIO(data)).read(n))
    with pytest.raises(ValueError, match="older than the backup"):
        backup.restore(db.get_engine(), buf.getvalue(), replace_everything=True)
    wrong = dict(manifest, tables={**manifest["tables"], "jobs": {**manifest["tables"]["jobs"], "rows": 999}})        # a file that does not add up
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in zipfile.ZipFile(io.BytesIO(data)).namelist():
            z.writestr(n, json.dumps(wrong) if n == "manifest.json" else zipfile.ZipFile(io.BytesIO(data)).read(n))
    with pytest.raises(ValueError, match="rows loaded"):
        backup.restore(db.get_engine(), buf.getvalue(), replace_everything=True)
    assert _fingerprint() == before                                              # (all or nothing: the failed restore left the data as it was)


def test_the_download_is_recorded_and_the_last_one_is_found():
    admin = f.employee("ada", "admin")
    assert backup.last_download() is None or str(backup.last_download()) == "NaT"
    _, manifest = backup.export()
    backup.record_download(manifest, 1234)
    row = db.df_fresh("SELECT action, entity, detail FROM audit_log WHERE action = 'backup.download'").iloc[0]
    assert row["entity"] == "backup" and row["detail"]["bytes"] == 1234 and admin
    assert str(backup.last_download()) not in ("None", "NaT")


def test_the_load_order_puts_every_table_after_the_tables_it_points_at():
    with db.get_engine().connect() as conn:
        order = backup.load_order(conn, backup._tables(conn))
        for child, parent in conn.exec_driver_sql("SELECT c.conrelid::regclass::text, c.confrelid::regclass::text FROM pg_constraint c WHERE c.contype = 'f' AND c.conrelid <> c.confrelid"):
            assert order.index(parent.strip('"')) < order.index(child.strip('"')), (parent, child)
    assert items  # (imported for the plant)


def test_the_restore_tool_replaces_the_data_and_gives_one_administrator_a_temporary_password(tmp_path, capsys):
    from tools import restore_backup
    x, admin, _ = _busy_shop()
    before = _fingerprint()
    f.employee("sam", "supervisor")
    data, _ = backup.export()
    (tmp_path / "b.zip").write_bytes(data)
    services.delete_job(x["job"], by=admin)
    with pytest.raises(ValueError, match="deletes everything"):
        restore_backup.main([str(tmp_path / "b.zip")])
    assert restore_backup.main([str(tmp_path / "b.zip"), "--replace-everything", "--admin", "ada"]) == 0
    out = capsys.readouterr().out
    temp = out.split("Temporary password for ada: ")[1].split()[0]
    row = db.df_fresh("SELECT password_hash, must_change FROM employees WHERE username = 'ada'").iloc[0]
    assert auth.verify_password(temp, row["password_hash"]) and row["must_change"]
    assert db.scalar("SELECT password_hash FROM employees WHERE username = 'sam'") == "!not-in-backup"
    assert db.scalar("SELECT COUNT(*) FROM jobs WHERE id = :j", j=x["job"]) == 1 and before["tasks"] == _fingerprint()["tasks"]


def test_the_backup_area_prepares_a_file_for_an_admin_and_says_when_the_last_one_was_made():
    from tests.test_pages import signed_in
    admin = f.employee("ada", "admin")
    f.job("J-5")
    at = signed_in("views/setups.py", admin)
    at.session_state["setups_area"] = "Backup"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("No backup has been made" in w.value for w in at.warning)
    at.button(key="backup-prepare").click().run()
    assert not at.exception, [e.value for e in at.exception]
    made = at.session_state["_backup"]
    assert made["name"].startswith("merp-backup-") and made["name"].endswith(".zip") and made["rows"] > 0
    assert backup.read_manifest(made["data"])["app"] == "MERP"
    assert [d.proto.label for d in at.get("download_button")] == [f"Download {made['name']}"]
    assert any("The last backup was made on" in s.value and s.value.endswith("(today).") for s in at.success)
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'backup.download'") == 1
    sup = f.employee("sam", "supervisor")
    refused = signed_in("views/setups.py", sup, token="tok-sup-b")
    refused.run()
    assert refused.error and not refused.get("download_button")                        # (the page is for administrators only)
