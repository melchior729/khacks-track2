"""SQLite connection, source registration and idempotent insert helpers."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
REPO_ROOT = Path(__file__).resolve().parents[2]


def default_data_dir() -> Path:
    """Directory that holds Avonbrook/... (the unzipped event download)."""
    return Path(os.environ.get("PASSPORT_DATA_DIR", REPO_ROOT / "data"))


def default_db_path(data_dir: Path) -> Path:
    return Path(os.environ.get("PASSPORT_DB", REPO_ROOT / "amb230_passport.sqlite"))


def connect(db_path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def register_source(conn, data_dir: Path, archive_path: str, document_type: str,
                    import_mode: str, public_label: str | None = None) -> tuple[int, bool]:
    """Register an original file. Returns (source_file_id, is_new).

    Identical content at the same archive path reuses the existing row; changed content
    at the same path gets a new row that supersedes the earlier one, so versions can be compared.
    """
    path = Path(data_dir) / archive_path
    if not path.is_file():
        raise FileNotFoundError(f"{archive_path} not found under {data_dir}")
    digest = sha256_file(path)
    row = conn.execute("SELECT id FROM source_files WHERE archive_path = ? AND sha256 = ?",
                       (archive_path, digest)).fetchone()
    if row:
        return row["id"], False
    prev = conn.execute("SELECT max(id) AS id FROM source_files WHERE archive_path = ?",
                        (archive_path,)).fetchone()["id"]
    cur = conn.execute(
        "INSERT INTO source_files (file_name, archive_path, document_type, sha256, size_bytes,"
        " public_label, supersedes_id, import_mode) VALUES (?,?,?,?,?,?,?,?)",
        (path.name, archive_path, document_type, digest, path.stat().st_size,
         public_label, prev, import_mode))
    return cur.lastrowid, True


def index_text(conn, source_file_id: int, locator: str, text: str) -> None:
    exists = conn.execute("SELECT 1 FROM source_text WHERE source_file_id = ? AND source_locator = ?",
                          (source_file_id, locator)).fetchone()
    if not exists and text.strip():
        conn.execute("INSERT INTO source_text (text, source_file_id, source_locator) VALUES (?,?,?)",
                     (text, source_file_id, locator))


def ensure(conn, table: str, keys: dict, values: dict | None = None, id_col: str = "id"):
    """Insert a row unless one with the same natural key exists; return its id.

    Existing rows are never overwritten, so re-imports keep earlier data and approvals.
    """
    cols = {**keys, **(values or {})}
    conn.execute(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        " ON CONFLICT DO NOTHING",
        tuple(cols.values()))
    where = " AND ".join(f"{k} IS ?" for k in keys)
    return conn.execute(f"SELECT {id_col} FROM {table} WHERE {where}", tuple(keys.values())).fetchone()[0]


def add_claim(conn, *, subject_type, subject_key, field, scope, source_file_id, source_locator,
              extracted_by, value_num=None, value_text=None, unit=None, as_of=None,
              raw_value=None, source_status=None, source_note=None) -> int:
    keys = dict(source_file_id=source_file_id, source_locator=source_locator,
                subject_type=subject_type, subject_key=subject_key, field=field, scope=scope)
    values = dict(value_num=value_num, value_text=value_text, unit=unit, as_of=as_of,
                  raw_value=raw_value, source_status=source_status, source_note=source_note,
                  extracted_by=extracted_by)
    return ensure(conn, "claims", keys, values)
