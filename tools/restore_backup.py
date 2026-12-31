"""Put a MERP backup (the ZIP from Setups > Backup) back into a database. Run by a person who looks after the app, on a computer that can reach the database.

    DATABASE_URL=postgresql://... python tools/restore_backup.py merp-backup-2026-01-31.zip --replace-everything [--admin ada]

It DELETES everything in that database and loads the backup instead, all or nothing. Passwords are not in a backup: the chosen administrator (the first one when
--admin is not given) gets a temporary password, printed once, that must be changed at the first sign-in; the others are set again in the Accounts page.
Everybody is signed out. Use the database host's point-in-time restore first when the question is "undo the last hour"."""
import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from merp import auth, backup, db  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", help="the backup ZIP")
    ap.add_argument("--replace-everything", action="store_true", help="required: the database's present content is deleted")
    ap.add_argument("--admin", help="username of the administrator who gets a temporary password (default: the first administrator)")
    args = ap.parse_args(argv)
    data = Path(args.file).read_bytes()
    manifest = backup.read_manifest(data)
    engine = db.get_engine()                      # starts the schema up to date, so a backup of an older version loads
    print(f"Backup made {manifest['created_at']}: {sum(t['rows'] for t in manifest['tables'].values())} rows in {len(manifest['tables'])} tables.")
    loaded = backup.restore(engine, data, replace_everything=args.replace_everything)
    temp = secrets.token_urlsafe(9)
    with engine.begin() as conn:
        who = conn.exec_driver_sql("SELECT id, username FROM employees WHERE role = 'admin' AND active AND (%s::text IS NULL OR username = %s) ORDER BY id LIMIT 1",
                                   (args.admin, args.admin)).first()
        if who is None:
            print("Restored, but there is no active administrator to give a password to. Create one in the app's first-time screen is not possible now: "
                  "set one in SQL (employees.password_hash).")
            return 1
        conn.exec_driver_sql("UPDATE employees SET password_hash = %s, must_change = TRUE, failed_attempts = 0, locked_until = NULL WHERE id = %s",
                             (auth.hash_password(temp), who[0]))
    print(f"Restored {sum(loaded.values())} rows into {len(loaded)} tables. Everybody is signed out.")
    print(f"Temporary password for {who[1]}: {temp}   (it must be changed at the first sign-in)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
