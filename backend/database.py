from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from dotenv import load_dotenv


load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "overspeed.db"
DB_PATH = Path(os.getenv("SQLITE_DB_PATH", str(DEFAULT_DB_PATH)))


def normalize_vehicle_number(vehicle_number: str) -> str:
    """Normalize a number plate so matching works across formatting styles."""
    return re.sub(r"[^A-Za-z0-9]", "", vehicle_number or "").upper().strip()


def _ensure_db_dir() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_connection() -> Generator[sqlite3.Connection, None, None]:
    _ensure_db_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # FIX: enable WAL mode for better concurrent read performance
    conn.execute("PRAGMA journal_mode=WAL;")
    # FIX: enable foreign keys
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_connection() as conn:
        cur = conn.cursor()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicles (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_number TEXT    UNIQUE NOT NULL,
                owner_name     TEXT    NOT NULL,
                email          TEXT    NOT NULL,
                phone          TEXT,
                address        TEXT,
                vehicle_type   TEXT
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS violations (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                challan_id       TEXT    NOT NULL UNIQUE,
                vehicle_number   TEXT    NOT NULL,
                speed_kmph       REAL    NOT NULL,
                speed_limit_kmph REAL    NOT NULL,
                location         TEXT,
                fine_amount      REAL    NOT NULL,
                timestamp        TEXT    NOT NULL,
                image_path       TEXT,
                video_path       TEXT,
                pdf_path         TEXT,
                email_sent       INTEGER DEFAULT 0
            )
            """
        )

        # FIX: add indexes for common query patterns
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_violations_vehicle ON violations(vehicle_number)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_violations_timestamp ON violations(timestamp)"
        )

        # Seed sample vehicle data only once
        cur.execute("SELECT COUNT(*) AS c FROM vehicles")
        count = cur.fetchone()["c"]
        if count == 0:
            sample_data = [
                (
                    "GJ01AB1234",
                    "Arjun Patel",
                    "arjun.patel@gmail.com",
                    "+91-9876543210",
                    "12, SG Highway, Ahmedabad, Gujarat",
                    "Car",
                ),
            ]
            cur.executemany(
                """
                INSERT INTO vehicles (vehicle_number, owner_name, email, phone, address, vehicle_type)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                sample_data,
            )


def get_vehicle_by_number(vehicle_number: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM vehicles WHERE vehicle_number = ?",
            (normalize_vehicle_number(vehicle_number),),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def insert_violation(data: Dict[str, Any]) -> int:
    with get_connection() as conn:
        cur = conn.cursor()
        # FIX: use INSERT OR IGNORE to avoid duplicate challan_id errors on retry
        cur.execute(
            """
            INSERT OR IGNORE INTO violations (
                challan_id,
                vehicle_number,
                speed_kmph,
                speed_limit_kmph,
                location,
                fine_amount,
                timestamp,
                image_path,
                video_path,
                pdf_path,
                email_sent
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["challan_id"],
                data["vehicle_number"],
                data["speed_kmph"],
                data["speed_limit_kmph"],
                data.get("location"),
                data["fine_amount"],
                data["timestamp"],
                data.get("image_path"),
                data.get("video_path"),
                data.get("pdf_path"),
                int(bool(data.get("email_sent", False))),
            ),
        )
        return cur.lastrowid or 0


def update_violation_email_sent(challan_id: str) -> None:
    """Mark an existing violation record as having had its email sent."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE violations SET email_sent = 1 WHERE challan_id = ?",
            (challan_id,),
        )


def list_violations(
    vehicle_number: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    query = "SELECT * FROM violations WHERE 1=1"
    params: List[Any] = []

    if vehicle_number:
        query += " AND vehicle_number = ?"
        params.append(normalize_vehicle_number(vehicle_number))
    if from_date:
        query += " AND date(timestamp) >= date(?)"
        params.append(from_date)
    if to_date:
        query += " AND date(timestamp) <= date(?)"
        params.append(to_date)

    query += " ORDER BY datetime(timestamp) DESC"

    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(query, tuple(params))
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def list_vehicles() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM vehicles ORDER BY id ASC")
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def upsert_vehicle(data: Dict[str, Any]) -> None:
    """Insert or update a vehicle record."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO vehicles (vehicle_number, owner_name, email, phone, address, vehicle_type)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(vehicle_number) DO UPDATE SET
                owner_name   = excluded.owner_name,
                email        = excluded.email,
                phone        = excluded.phone,
                address      = excluded.address,
                vehicle_type = excluded.vehicle_type
            """,
            (
                normalize_vehicle_number(data["vehicle_number"]),
                data["owner_name"],
                data["email"],
                data.get("phone"),
                data.get("address"),
                data.get("vehicle_type"),
            ),
        )