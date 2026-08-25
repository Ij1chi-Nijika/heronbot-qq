from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


class ViolationStore:
    def __init__(self, path: Path, window_days: int) -> None:
        self.path = path
        self.window_days = window_days
        self._lock = asyncio.Lock()

    async def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS violations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_violations_lookup "
                "ON violations(group_id, user_id, created_at)"
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS moderation_settings (
                    group_id INTEGER PRIMARY KEY,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS blocked_users (
                    group_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (group_id, user_id)
                )
                """
            )

    async def block_user(self, group_id: int, user_id: int) -> bool:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO blocked_users "
                    "(group_id, user_id, created_at) VALUES (?, ?, ?)",
                    (group_id, user_id, datetime.now(timezone.utc).isoformat()),
                )
        return cursor.rowcount > 0

    async def unblock_user(self, group_id: int, user_id: int) -> bool:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                cursor = db.execute(
                    "DELETE FROM blocked_users WHERE group_id = ? AND user_id = ?",
                    (group_id, user_id),
                )
        return cursor.rowcount > 0

    async def is_blocked(self, group_id: int, user_id: int) -> bool:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                row = db.execute(
                    "SELECT 1 FROM blocked_users WHERE group_id = ? AND user_id = ?",
                    (group_id, user_id),
                ).fetchone()
        return row is not None

    async def is_enabled(self, group_id: int) -> bool:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                row = db.execute(
                    "SELECT enabled FROM moderation_settings WHERE group_id = ?",
                    (group_id,),
                ).fetchone()
        return True if row is None else bool(row[0])

    async def set_enabled(self, group_id: int, enabled: bool) -> None:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                db.execute(
                    "INSERT INTO moderation_settings (group_id, enabled) VALUES (?, ?) "
                    "ON CONFLICT(group_id) DO UPDATE SET enabled = excluded.enabled",
                    (group_id, int(enabled)),
                )

    async def delete_user_violations(self, group_id: int, user_id: int) -> int:
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                cursor = db.execute(
                    "DELETE FROM violations WHERE group_id = ? AND user_id = ?",
                    (group_id, user_id),
                )
        return cursor.rowcount

    async def add(
        self,
        *,
        group_id: int,
        user_id: int,
        category: str,
        reason: str,
        message_id: int,
        now: datetime | None = None,
    ) -> int:
        now = now or datetime.now(timezone.utc)
        cutoff = now - timedelta(days=self.window_days)
        async with self._lock:
            with sqlite3.connect(self.path) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "DELETE FROM violations WHERE created_at < ?",
                    (cutoff.isoformat(),),
                )
                db.execute(
                    "INSERT INTO violations "
                    "(group_id, user_id, category, reason, message_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (group_id, user_id, category, reason, message_id, now.isoformat()),
                )
                cursor = db.execute(
                    "SELECT COUNT(*) FROM violations "
                    "WHERE group_id = ? AND user_id = ? AND created_at >= ?",
                    (group_id, user_id, cutoff.isoformat()),
                )
                row = cursor.fetchone()
        return int(row[0]) if row else 1
