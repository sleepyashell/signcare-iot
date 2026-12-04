"""Penyimpanan lokal SQLite & ekspor CSV untuk log shift Nurse Station."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from config import DB_PATH, LABEL_PRIORITY

WIB = timezone(timedelta(hours=7))


def now_iso() -> str:
    """Kembalikan timestamp ISO-8601 dalam WIB (+07:00)."""
    return datetime.now(WIB).isoformat(timespec="seconds")


def _connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Inisialisasi tabel calls dan bed_status jika belum ada."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bed_id TEXT NOT NULL,
                label TEXT NOT NULL,
                priority TEXT NOT NULL,
                confidence REAL NOT NULL,
                distance_cm REAL,
                ldr_raw INTEGER,
                led_assist INTEGER DEFAULT 0,
                device_timestamp_ms INTEGER,
                received_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Menunggu',
                acked_at TEXT,
                source TEXT NOT NULL DEFAULT 'mqtt'
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bed_status (
                bed_id TEXT PRIMARY KEY,
                online INTEGER NOT NULL DEFAULT 1,
                distance_cm REAL,
                ldr_raw INTEGER,
                led_assist INTEGER DEFAULT 0,
                last_seen TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'mqtt'
            );
            """
        )


def record_call(
    payload: dict[str, Any],
    source: str = "mqtt",
    db_path: Path = DB_PATH,
) -> int:
    """Simpan event panggilan pasien dari MQTT atau simulator."""
    bed_id = str(payload.get("bed_id", "Kasur-1")).strip() or "Kasur-1"
    label = str(payload.get("label", "")).strip()
    priority = str(payload.get("priority") or LABEL_PRIORITY.get(label, "Biasa"))
    confidence = float(payload.get("confidence", 0.0))
    distance_cm = payload.get("distance_cm")
    ldr_raw = payload.get("ldr_raw")
    led_assist = 1 if payload.get("led_assist") else 0
    device_ts = payload.get("timestamp_ms")
    received_at = now_iso()

    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO calls (
                bed_id, label, priority, confidence,
                distance_cm, ldr_raw, led_assist,
                device_timestamp_ms, received_at, status, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Menunggu', ?)
            """,
            (
                bed_id,
                label,
                priority,
                confidence,
                float(distance_cm) if distance_cm is not None else None,
                int(ldr_raw) if ldr_raw is not None else None,
                led_assist,
                int(device_ts) if device_ts is not None else None,
                received_at,
                source,
            ),
        )
        # Perbarui juga heartbeat kasur sebagai online
        conn.execute(
            """
            INSERT INTO bed_status (bed_id, online, distance_cm, ldr_raw, led_assist, last_seen, source)
            VALUES (?, 1, ?, ?, ?, ?, ?)
            ON CONFLICT(bed_id) DO UPDATE SET
                online = 1,
                distance_cm = COALESCE(excluded.distance_cm, bed_status.distance_cm),
                ldr_raw = COALESCE(excluded.ldr_raw, bed_status.ldr_raw),
                led_assist = excluded.led_assist,
                last_seen = excluded.last_seen,
                source = excluded.source
            """,
            (
                bed_id,
                float(distance_cm) if distance_cm is not None else None,
                int(ldr_raw) if ldr_raw is not None else None,
                led_assist,
                received_at,
                source,
            ),
        )
        return int(cur.lastrowid)


def upsert_bed_status(
    payload: dict[str, Any],
    source: str = "mqtt",
    db_path: Path = DB_PATH,
) -> None:
    """Simpan atau perbarui status heartbeat / LWT kasur."""
    bed_id = str(payload.get("bed_id", "Kasur-1")).strip() or "Kasur-1"
    online = 1 if payload.get("online", True) else 0
    distance_cm = payload.get("distance_cm")
    ldr_raw = payload.get("ldr_raw")
    led_assist = 1 if payload.get("led_assist") else 0
    last_seen = now_iso()

    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO bed_status (bed_id, online, distance_cm, ldr_raw, led_assist, last_seen, source)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(bed_id) DO UPDATE SET
                online = excluded.online,
                distance_cm = COALESCE(excluded.distance_cm, bed_status.distance_cm),
                ldr_raw = COALESCE(excluded.ldr_raw, bed_status.ldr_raw),
                led_assist = excluded.led_assist,
                last_seen = excluded.last_seen,
                source = excluded.source
            """,
            (
                bed_id,
                online,
                float(distance_cm) if distance_cm is not None else None,
                int(ldr_raw) if ldr_raw is not None else None,
                led_assist,
                last_seen,
                source,
            ),
        )


def acknowledge_bed_calls(
    bed_id: str,
    call_id: int | None = None,
    db_path: Path = DB_PATH,
) -> str:
    """Tandai panggilan sebagai 'Menuju' dan kembalikan waktu ack ISO-8601."""
    acked_at = now_iso()
    with _connect(db_path) as conn:
        if call_id is not None:
            conn.execute(
                "UPDATE calls SET status = 'Menuju', acked_at = ? WHERE id = ?",
                (acked_at, call_id),
            )
        else:
            conn.execute(
                """
                UPDATE calls
                SET status = 'Menuju', acked_at = ?
                WHERE bed_id = ? AND status = 'Menunggu'
                """,
                (acked_at, bed_id),
            )
    return acked_at


def get_active_calls(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Ambil semua panggilan berstatus 'Menunggu', diurutkan berdasarkan prioritas."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM calls
            WHERE status = 'Menunggu'
            ORDER BY
                CASE priority
                    WHEN 'Tinggi' THEN 0
                    WHEN 'Sedang' THEN 1
                    ELSE 2
                END,
                id DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_all_calls_df(limit: int = 500, db_path: Path = DB_PATH) -> pd.DataFrame:
    """Ambil riwayat log panggilan dalam bentuk DataFrame."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM calls ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    if not rows:
        return pd.DataFrame(
            columns=[
                "id",
                "bed_id",
                "label",
                "priority",
                "confidence",
                "distance_cm",
                "ldr_raw",
                "led_assist",
                "received_at",
                "status",
                "acked_at",
                "source",
            ]
        )
    return pd.DataFrame([dict(r) for r in rows])


def get_bed_statuses(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Ambil status terbaru seluruh kasur terdaftar."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM bed_status ORDER BY bed_id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_latest_call_id(db_path: Path = DB_PATH) -> int:
    """Ambil ID panggilan terbaru untuk deteksi alert suara di UI."""
    with _connect(db_path) as conn:
        row = conn.execute("SELECT MAX(id) AS max_id FROM calls").fetchone()
    return int(row["max_id"]) if row and row["max_id"] is not None else 0


def clear_all_logs(db_path: Path = DB_PATH) -> None:
    """Bersihkan seluruh data panggilan dan status kasur (untuk reset simulasi/shift)."""
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM calls")
        conn.execute("DELETE FROM bed_status")
