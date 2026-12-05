"""Every column is classified: sensitive (BLOB) or plain. A new column fails this test."""

from pathlib import Path

from storage.db import open_db
from storage.schema import PLAIN_COLUMNS, SENSITIVE_COLUMNS


def test_every_column_is_classified(tmp_path: Path) -> None:
    db = open_db(tmp_path / "llw.db")
    tables = [
        r[0]
        for r in db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    assert set(tables) == set(SENSITIVE_COLUMNS) == set(PLAIN_COLUMNS)
    for table in tables:
        for _, name, ctype, *_ in db.connection.execute(f"PRAGMA table_info({table})"):
            sensitive = name in SENSITIVE_COLUMNS[table]
            plain = name in PLAIN_COLUMNS[table]
            assert sensitive != plain, f"{table}.{name} non classificata"
            if sensitive:
                assert ctype == "BLOB", f"{table}.{name} deve essere BLOB"
    db.close()


def test_classification_has_no_stale_columns(tmp_path: Path) -> None:
    db = open_db(tmp_path / "llw.db")
    for table in SENSITIVE_COLUMNS:
        real = {r[1] for r in db.connection.execute(f"PRAGMA table_info({table})")}
        assert (SENSITIVE_COLUMNS[table] | PLAIN_COLUMNS[table]) == real
    db.close()
