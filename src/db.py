"""
Database layer for ATM journal reporting.

Phase 1 scope:
- Keep parser logic unchanged.
- Provide a standalone DB module with schema creation and insert helpers.
- Default to SQLite (built into Python).
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from typing import List, Optional

from .models import EventRecord, TransactionRecord


def connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Create and return a SQLite connection.

    Parameters
    ----------
    db_path : str | None
        Destination path for the SQLite DB file.
        If omitted, defaults to <project_root>/runtime/db/atm_reports.db.

    Returns
    -------
    sqlite3.Connection
        Open SQLite connection with foreign keys enabled.
    """
    if not db_path:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        db_dir = os.path.join(project_root, "runtime", "db")
        os.makedirs(db_dir, exist_ok=True)
        db_path = os.path.join(db_dir, "atm_reports.db")

    parent_dir = os.path.dirname(os.path.abspath(db_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create required tables and indexes if they do not exist.

    Notes
    -----
    This function does not close the connection.
    Caller controls commit/rollback boundaries.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS log_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_name TEXT NOT NULL,
            source_path TEXT,
            file_date TEXT,
            source_format TEXT,
            atm_vendor TEXT,
            processed_at TEXT NOT NULL,
            status TEXT NOT NULL,
            parser_version TEXT,
            ingest_version TEXT,
            file_hash TEXT
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_file_id INTEGER NOT NULL,
            session_no INTEGER NOT NULL,
            receipt_no INTEGER NOT NULL,
            source_file TEXT,
            date_time TEXT,
            atm_id TEXT,
            seq_no TEXT,
            issuer_no TEXT,
            card_number TEXT,
            account_no TEXT,
            transaction_type TEXT,
            amt_requested REAL,
            amt_authorized REAL,
            bnet_trace_no TEXT,
            logkey TEXT,
            dispense_details TEXT,
            error_note TEXT,
            session_start_time TEXT,
            session_end_time TEXT,
            FOREIGN KEY (log_file_id) REFERENCES log_files(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_file_id INTEGER NOT NULL,
            session_no INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            event_text TEXT NOT NULL,
            FOREIGN KEY (log_file_id) REFERENCES log_files(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_log_files_file_date
            ON log_files(file_date);

        CREATE INDEX IF NOT EXISTS idx_log_files_hash_status
            ON log_files(file_hash, status);

        CREATE INDEX IF NOT EXISTS idx_tx_log_file_id
            ON transactions(log_file_id);

        CREATE INDEX IF NOT EXISTS idx_tx_type
            ON transactions(transaction_type);

        CREATE INDEX IF NOT EXISTS idx_evt_log_file_id
            ON events(log_file_id);

        CREATE INDEX IF NOT EXISTS idx_evt_session_timestamp
            ON events(session_no, timestamp);
        """
    )

    # Backfill schema for existing DB files created before dispense_details existed.
    tx_cols = {row[1] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()}
    if "dispense_details" not in tx_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN dispense_details TEXT")
    if "source_file" not in tx_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN source_file TEXT")

    # Backfill schema for existing DB files created before log_files metadata columns existed.
    lf_cols = {row[1] for row in conn.execute("PRAGMA table_info(log_files)").fetchall()}
    if "source_format" not in lf_cols:
        conn.execute("ALTER TABLE log_files ADD COLUMN source_format TEXT")
    if "atm_vendor" not in lf_cols:
        conn.execute("ALTER TABLE log_files ADD COLUMN atm_vendor TEXT")
    if "ingest_version" not in lf_cols:
        conn.execute("ALTER TABLE log_files ADD COLUMN ingest_version TEXT")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_log_files_source_format ON log_files(source_format)"
    )


def compute_file_sha256(file_path: str, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hash of a file and return it as a hex string."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def is_file_processed_successfully(conn: sqlite3.Connection, file_hash: str) -> bool:
    """Return True if this file hash was already stored with SUCCESS status."""
    cur = conn.execute(
        """
        SELECT 1
        FROM log_files
        WHERE file_hash = ? AND status = 'SUCCESS'
        LIMIT 1
        """,
        (file_hash,),
    )
    return cur.fetchone() is not None


def insert_log_file(
    conn: sqlite3.Connection,
    file_name: str,
    source_path: str = "",
    file_date: str = "",
    source_format: str = "",
    atm_vendor: str = "",
    status: str = "SUCCESS",
    parser_version: str = "1.0",
    ingest_version: str = "",
    file_hash: str = "",
) -> int:
    """Insert one processed log file row and return its generated id."""
    cur = conn.execute(
        """
        INSERT INTO log_files (
            file_name,
            source_path,
            file_date,
            source_format,
            atm_vendor,
            processed_at,
            status,
            parser_version,
            ingest_version,
            file_hash
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            file_name,
            source_path,
            file_date,
            source_format,
            atm_vendor,
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            status,
            parser_version,
            ingest_version,
            file_hash,
        ),
    )
    return int(cur.lastrowid)


def _txn_values(log_file_id: int, tx: TransactionRecord) -> tuple:
    return (
        log_file_id,
        tx.session_no,
        tx.receipt_no,
        tx.source_file,
        tx.date_time,
        tx.atm_id,
        tx.seq_no,
        tx.issuer_no,
        tx.card_number,
        tx.account_no,
        tx.transaction_type,
        tx.amt_requested,
        tx.amt_authorized,
        tx.bnet_trace_no,
        tx.logkey,
        tx.dispense_details,
        tx.error_note,
        tx.session_start_time,
        tx.session_end_time,
    )


def insert_transactions(
    conn: sqlite3.Connection,
    log_file_id: int,
    transactions: List[TransactionRecord],
) -> int:
    """Insert transaction rows and return number of inserted records."""
    if not transactions:
        return 0

    sql = """
        INSERT INTO transactions (
            log_file_id,
            session_no,
            receipt_no,
            source_file,
            date_time,
            atm_id,
            seq_no,
            issuer_no,
            card_number,
            account_no,
            transaction_type,
            amt_requested,
            amt_authorized,
            bnet_trace_no,
            logkey,
            dispense_details,
            error_note,
            session_start_time,
            session_end_time
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    values = [_txn_values(log_file_id, tx) for tx in transactions]
    cur = conn.executemany(sql, values)
    return cur.rowcount if cur.rowcount is not None else len(values)


def _evt_values(log_file_id: int, evt: EventRecord) -> tuple:
    return (
        log_file_id,
        evt.session_no,
        evt.timestamp,
        evt.event_text,
    )


def insert_events(
    conn: sqlite3.Connection,
    log_file_id: int,
    events: List[EventRecord],
) -> int:
    """Insert event rows and return number of inserted records."""
    if not events:
        return 0

    sql = """
        INSERT INTO events (
            log_file_id,
            session_no,
            timestamp,
            event_text
        )
        VALUES (?, ?, ?, ?)
    """

    values = [_evt_values(log_file_id, evt) for evt in events]
    cur = conn.executemany(sql, values)
    return cur.rowcount if cur.rowcount is not None else len(values)
