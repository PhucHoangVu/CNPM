
from pathlib import Path
import sqlite3

from flask import current_app, g


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = PROJECT_ROOT / "db" / "schema.sql"
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "cinema.db"


def connect_database(database_path):
    """Create a SQLite connection with the project's required settings."""
    connection = sqlite3.connect(
        str(database_path),
        timeout=5.0,
        isolation_level=None
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_database(database_path):
    """Initialize a new database from the group's shared schema."""
    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(
            f"Không tìm thấy schema: {SCHEMA_PATH}"
        )

    connection = connect_database(database_path)

    try:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if version == 1:
            return

        if version != 0:
            raise RuntimeError(
                f"Database version không được hỗ trợ: {version}"
            )

        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        connection.executescript(schema)

        new_version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if new_version != 1:
            raise RuntimeError(
                "Khởi tạo database không thành công."
            )
    finally:
        connection.close()


def get_db_connection():
    """Get the application-level SQLite connection for this request."""
    if "db" not in g:
        database_path = current_app.config["DATABASE"]
        g.db = connect_database(database_path)

    return g.db


def close_db_connection(exception=None):
    """Close the application-level connection after the request."""
    connection = g.pop("db", None)

    if connection is not None:
        connection.close()
