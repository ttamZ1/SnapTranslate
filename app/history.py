"""Lightweight local SQLite translation history (text only, zero screenshots stored)."""

from __future__ import annotations

from contextlib import closing
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app.config import APP_DIR

HISTORY_DB_PATH = APP_DIR / "history.db"


@dataclass
class HistoryEntry:
    id: int
    created_at: float
    source_lang: str
    target_lang: str
    original_text: str
    translated_text: str
    ocr_engine: str


class TranslationHistory:
    def __init__(self, db_path: Path = HISTORY_DB_PATH, max_entries: int = 500) -> None:
        self._db_path = db_path
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at REAL NOT NULL,
                        source_lang TEXT NOT NULL,
                        target_lang TEXT NOT NULL,
                        original_text TEXT NOT NULL,
                        translated_text TEXT NOT NULL,
                        ocr_engine TEXT NOT NULL
                    )
                    """
                )

    def add(
        self,
        source_lang: str,
        target_lang: str,
        original_text: str,
        translated_text: str,
        ocr_engine: str,
    ) -> None:
        orig = original_text.strip()
        trans = translated_text.strip()
        if not orig or not trans:
            return
        with self._lock, closing(self._connect()) as conn:
            with conn:
                last = conn.execute(
                    "SELECT original_text, target_lang FROM history ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if last and last["original_text"] == orig and last["target_lang"] == target_lang:
                    return
                conn.execute(
                    """
                    INSERT INTO history (created_at, source_lang, target_lang, original_text, translated_text, ocr_engine)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (time.time(), source_lang, target_lang, orig, trans, ocr_engine),
                )
                conn.execute(
                    """
                    DELETE FROM history WHERE id NOT IN (
                        SELECT id FROM history ORDER BY id DESC LIMIT ?
                    )
                    """,
                    (self._max_entries,),
                )

    def search(self, query: str = "", limit: int = 80) -> list[HistoryEntry]:
        q = query.strip()
        with self._lock, closing(self._connect()) as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT * FROM history
                    WHERE original_text LIKE ? OR translated_text LIKE ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            HistoryEntry(
                id=int(r["id"]),
                created_at=float(r["created_at"]),
                source_lang=str(r["source_lang"]),
                target_lang=str(r["target_lang"]),
                original_text=str(r["original_text"]),
                translated_text=str(r["translated_text"]),
                ocr_engine=str(r["ocr_engine"]),
            )
            for r in rows
        ]

    def clear(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            with conn:
                conn.execute("DELETE FROM history")
