"""A backup the administrator can keep, and the way back from it.

export() writes one ZIP: a CSV per table of the database, all read in one snapshot (so the tables agree with each other), and manifest.json (what the file is,
when it was made, the migrations the database had run, and every table with its columns and number of rows).
Never in the file: the sign-in sessions (a token in a file would be a key) and the password of every account (the column is there but holds a marker).
restore() puts a backup back into a database that has the same or a newer schema (start the app on it once first): it empties every table, loads the CSVs
in an order the foreign keys accept, sets the id counters past the loaded rows and checks the row counts, all in one transaction (all or nothing).

This is a safety copy of the data, not a replacement for the database host's own point-in-time restore: use that first for "undo the last hour".
The CSVs are also readable by anybody (a spreadsheet), which is how one erased job can be looked up."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone

from sqlalchemy import text

from merp import audit, db

FORMAT = 1
NOT_IN_BACKUP_TABLES = {"login_sessions"}                 # sign-in tokens (hashed): never written to a file
KEPT_BY_THE_DATABASE = {"schema_migrations"}              # the target's own record of the migrations it ran
MASKED = {("employees", "password_hash"): "!not-in-backup"}       # column -> the marker written in its place (an account has no password after a restore)
AUDIT_ACTION = "backup.download"
STALE_DAYS = 30                                           # Setups > Health asks for a new backup after this many days


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tables(conn) -> list[str]:
    return [r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"))]


def _columns(conn, table: str) -> list[str]:
    return [r[0] for r in conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = :t "
                                            "ORDER BY ordinal_position"), {"t": table})]


def load_order(conn, tables: list[str]) -> list[str]:
    """The tables, each after the tables its foreign keys point at (a table pointing at itself is fine: a COPY checks its rows when it ends)."""
    deps = {t: set() for t in tables}
    for child, parent in conn.execute(text("""
            SELECT c.conrelid::regclass::text, c.confrelid::regclass::text FROM pg_constraint c
            JOIN pg_namespace n ON n.oid = c.connamespace WHERE c.contype = 'f' AND n.nspname = 'public' AND c.conrelid <> c.confrelid""")):
        child, parent = child.strip('"'), parent.strip('"')
        if child in deps and parent in deps:
            deps[child].add(parent)
    out: list[str] = []
    while deps:
        ready = sorted(t for t, d in deps.items() if not d)
        if not ready:
            raise RuntimeError("The tables point at each other in a circle: " + ", ".join(sorted(deps)))
        out += ready
        for t in ready:
            del deps[t]
        for d in deps.values():
            d.difference_update(ready)
    return out


def _select_for(table: str, cols: list[str]) -> str:
    parts = [(f"'{MASKED[(table, c)]}'::text AS {_q(c)}" if (table, c) in MASKED else _q(c)) for c in cols]
    return f"SELECT {', '.join(parts)} FROM {_q(table)}"


def export(engine=None) -> tuple[bytes, dict]:
    """(the ZIP as bytes, its manifest). Reads every table in one transaction and one snapshot."""
    engine = engine or db.get_engine()
    buf = io.BytesIO()
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.exec_driver_sql("SET TIME ZONE 'UTC'")
        migrations = [r[0] for r in conn.execute(text("SELECT name FROM schema_migrations ORDER BY name"))]
        tables = [t for t in _tables(conn) if t not in NOT_IN_BACKUP_TABLES and t not in KEPT_BY_THE_DATABASE]
        manifest = {"app": "MERP", "format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "migrations": migrations,
                    "not_in_backup": {"tables": sorted(NOT_IN_BACKUP_TABLES), "columns": [f"{t}.{c}" for t, c in MASKED]}, "tables": {}}
        raw = conn.connection.driver_connection
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for t in tables:
                cols = _columns(conn, t)
                with z.open(f"{t}.csv", "w", force_zip64=True) as data:       # (straight into the ZIP: a table of files is large)
                    with raw.cursor() as cur, cur.copy(f"COPY ({_select_for(t, cols)}) TO STDOUT WITH (FORMAT csv, HEADER true)") as copy:
                        for chunk in copy:
                            data.write(bytes(chunk))
                n = conn.execute(text(f"SELECT COUNT(*) FROM {_q(t)}")).scalar()
                manifest["tables"][t] = {"rows": int(n), "columns": cols}
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return buf.getvalue(), manifest


def record_download(manifest: dict, size: int) -> None:
    audit.record(AUDIT_ACTION, "backup", None, {"rows": sum(t["rows"] for t in manifest["tables"].values()), "tables": len(manifest["tables"]), "bytes": int(size)})


def last_download():
    """When the last backup was made in the app (a timestamp), or None."""
    return db.df_fresh("SELECT MAX(at) AS at FROM audit_log WHERE action = :a", a=AUDIT_ACTION).iloc[0]["at"]


def read_manifest(data: bytes) -> dict:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        manifest = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError) as ex:
        raise ValueError("This is not a MERP backup file.") from ex
    if manifest.get("app") != "MERP" or manifest.get("format") != FORMAT:
        raise ValueError("This is not a MERP backup file of a version this app can read.")
    return manifest


def restore(engine, data: bytes, *, replace_everything: bool = False) -> dict:
    """Replace the whole content of the database by the backup. Needs replace_everything=True (it deletes what is there). The database must have run every
    migration the backup had (start the app on it once). All or nothing. Returns {table: rows loaded}. ValueError says what is wrong in plain words."""
    manifest = read_manifest(data)
    if not replace_everything:
        raise ValueError("Restoring deletes everything that is in the database now. Say so explicitly (replace_everything).")
    z = zipfile.ZipFile(io.BytesIO(data))
    loaded: dict[str, int] = {}
    with engine.begin() as conn:
        have = {r[0] for r in conn.execute(text("SELECT name FROM schema_migrations"))}
        missing = sorted(set(manifest["migrations"]) - have)
        if missing:
            raise ValueError("The database is older than the backup (missing " + ", ".join(missing) + "). Start the current version of the app on it once, then restore.")
        present = set(_tables(conn))
        absent = sorted(t for t in manifest["tables"] if t not in present)
        if absent:
            raise ValueError("The database has no table " + ", ".join(absent) + ".")
        conn.exec_driver_sql("SET TIME ZONE 'UTC'")
        everything = [t for t in sorted(present) if t not in KEPT_BY_THE_DATABASE]
        conn.exec_driver_sql("TRUNCATE " + ", ".join(_q(t) for t in everything) + " CASCADE")
        raw = conn.connection.driver_connection
        for t in load_order(conn, list(manifest["tables"])):
            csv_bytes = z.read(f"{t}.csv")
            header = csv_bytes.split(b"\n", 1)[0].decode().strip()
            cols = [c.strip('"') for c in header.split(",")]
            with raw.cursor() as cur, cur.copy(f"COPY {_q(t)} ({', '.join(_q(c) for c in cols)}) FROM STDIN WITH (FORMAT csv, HEADER true)") as copy:
                copy.write(csv_bytes)
        for t in manifest["tables"]:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {_q(t)}")).scalar()
            if int(n) != int(manifest["tables"][t]["rows"]):
                raise ValueError(f"Table {t}: {n} rows loaded, the backup has {manifest['tables'][t]['rows']}. Nothing was changed.")
            loaded[t] = int(n)
        for t, c in conn.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND column_default LIKE 'nextval%'")).fetchall():
            if t in loaded:
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{_q(t)}', '{c}'), COALESCE((SELECT MAX({_q(c)}) FROM {_q(t)}), 1), "
                                  f"(SELECT MAX({_q(c)}) IS NOT NULL FROM {_q(t)}))"))
    db._cached_df.clear()
    return loaded
