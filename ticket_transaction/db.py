from __future__ import annotations

import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "cinema.db"


def connect(path: str | Path = DEFAULT_DB) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def initialize(path: str | Path = DEFAULT_DB) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # The shared schema is owned by Minh and lives at repository root: db/schema.sql.
    schema_path = ROOT / "db" / "schema.sql"
    if not schema_path.exists():
        schema_path = ROOT.parent / "db" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")
    connection = connect(path)
    try:
        if connection.execute("PRAGMA user_version").fetchone()[0] == 1:
            return
        connection.executescript(schema)
    finally:
        connection.close()

