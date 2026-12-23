import os
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing

if os.getenv("APP_MODE") != "local" or not os.getenv("DEMO_DB"):
    raise SystemExit("Local database not configured.")

path = Path(os.environ["DEMO_DB"]).resolve(strict=True)

definitions = {
    "competency_approved_at": "TEXT",
    "competency_approved_by": "TEXT",
    "competency_revision": "INTEGER NOT NULL DEFAULT 0 CHECK (competency_revision >= 0)",
}

with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
    columns = {row[1] for row in db.execute("PRAGMA table_info(talent_roles)")}

    if not {"id", "owner_id", "competency_framework"}.issubset(columns):
        raise SystemExit("Unexpected database schema.")

    before = db.execute("SELECT COUNT(*) FROM talent_roles").fetchone()[0]

    missing = [name for name in definitions if name not in columns]

    if missing:
        backup_dir = Path(tempfile.mkdtemp(prefix=".approval-backup-", dir=Path.home()))
        backup = backup_dir / "database.bak"

        with closing(sqlite3.connect(backup)) as backup_db:
            db.backup(backup_db)

        print("Backup created:", backup)

        with db:
            db.execute("BEGIN IMMEDIATE")

            for name in missing:
                db.execute(f"ALTER TABLE talent_roles ADD COLUMN {name} {definitions[name]}")
                print("Added:", name)

    after = db.execute("SELECT COUNT(*) FROM talent_roles").fetchone()[0]
    integrity = db.execute("PRAGMA integrity_check").fetchone()[0]

    print("Records before:", before)
    print("Records after:", after)
    print("Integrity check:", integrity)

    assert before == after
    assert integrity == "ok"

    print("Verified columns:")

    for row in db.execute("PRAGMA table_info(talent_roles)"):
        if row[1] in definitions:
            print(row[1], row[2])

print("Database ready.")