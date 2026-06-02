"""Enterprise Change Detection - Monitor websites for content changes."""

from __future__ import annotations
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

from core.models import ChangeDetection
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class ChangeDetector:
    """Site change detection with content hashing and diffing."""

    # Patterns to ignore when comparing content
    IGNORE_PATTERNS = [
        r'csrf[_-]token["\']?\s*[:=]\s*["\'][^"\']+["\']',
        r'_token["\']?\s*[:=]\s*["\'][^"\']+["\']',
        r'session[_-]id["\']?\s*[:=]\s*["\'][^"\']+["\']',
        r'timestamp["\']?\s*[:=]\s*["\'][^"\']+["\']',
        r'nonce["\']?\s*[:=]\s*["\'][^"\']+["\']',
        r'data-cf-beacon="[^"]*"',
        r'__cf_bm=[^;"\']+',
    ]

    MAX_HISTORY = 50

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS change_monitors (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    name TEXT NOT NULL,
                    content_hash TEXT DEFAULT '',
                    last_hash TEXT DEFAULT '',
                    change_detected INTEGER DEFAULT 0,
                    last_checked TEXT,
                    check_interval_minutes INTEGER DEFAULT 60,
                    is_active INTEGER DEFAULT 1,
                    change_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS change_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    monitor_id TEXT NOT NULL,
                    old_hash TEXT NOT NULL,
                    new_hash TEXT NOT NULL,
                    diff_summary TEXT DEFAULT '',
                    checked_at TEXT NOT NULL,
                    content_preview TEXT DEFAULT ''
                )
            """)
            conn.commit()

    def add_monitor(self, url: str, name: str = "",
                    check_interval_minutes: int = 60) -> ChangeDetection:
        """Create a new change detection monitor."""
        monitor_id = str(uuid.uuid4())[:12]
        if not name:
            name = url.split("//")[-1].split("/")[0]

        monitor = ChangeDetection(
            id=monitor_id,
            url=url,
            name=name,
            check_interval_minutes=check_interval_minutes,
            is_active=True,
            created_at=datetime.utcnow(),
        )

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO change_monitors (id, url, name, content_hash, last_hash, "
                "change_detected, last_checked, check_interval_minutes, is_active, "
                "change_count, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (monitor.id, monitor.url, monitor.name, "", "",
                 0, None, monitor.check_interval_minutes,
                 1 if monitor.is_active else 0, 0,
                 monitor.created_at.isoformat())
            )
            conn.commit()

        logger.info(f"Change monitor created: {monitor_id} - {name}")
        return monitor

    def remove_monitor(self, monitor_id: str) -> bool:
        """Remove a change detection monitor."""
        with sqlite3.connect(str(self._db_path)) as conn:
            result = conn.execute("DELETE FROM change_monitors WHERE id = ?", (monitor_id,))
            conn.execute("DELETE FROM change_history WHERE monitor_id = ?", (monitor_id,))
            conn.commit()
            return result.rowcount > 0

    def check_changes(self, monitor_id: str, new_content: str) -> ChangeDetection:
        """Check a URL for changes against its stored hash."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM change_monitors WHERE id = ?", (monitor_id,)
            ).fetchone()

        if not row:
            raise ValueError(f"Monitor {monitor_id} not found")

        # Normalize content
        normalized = self._normalize_content(new_content)
        new_hash = hashlib.sha256(normalized.encode()).hexdigest()
        old_hash = row["content_hash"]

        changed = old_hash != "" and new_hash != old_hash

        # Update monitor
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "UPDATE change_monitors SET content_hash=?, last_hash=?, "
                "change_detected=?, last_checked=?, change_count=change_count+? WHERE id=?",
                (new_hash, old_hash,
                 1 if changed else 0,
                 datetime.utcnow().isoformat(),
                 1 if changed else 0,
                 monitor_id)
            )

            if changed:
                # Generate diff summary
                diff_summary = self._generate_diff_summary(old_hash, new_hash, new_content)
                preview = new_content[:500] if new_content else ""

                conn.execute(
                    "INSERT INTO change_history (monitor_id, old_hash, new_hash, "
                    "diff_summary, checked_at, content_preview) VALUES (?, ?, ?, ?, ?, ?)",
                    (monitor_id, old_hash, new_hash, diff_summary,
                     datetime.utcnow().isoformat(), preview)
                )

                # Trim history
                conn.execute(
                    "DELETE FROM change_history WHERE id NOT IN "
                    "(SELECT id FROM change_history WHERE monitor_id = ? "
                    "ORDER BY checked_at DESC LIMIT ?)",
                    (monitor_id, self.MAX_HISTORY)
                )

            conn.commit()

        if changed:
            logger.info(f"Change detected for monitor {monitor_id}")

        return ChangeDetection(
            id=monitor_id,
            url=row["url"],
            name=row["name"],
            content_hash=new_hash,
            last_hash=old_hash,
            change_detected=changed,
            last_checked=datetime.utcnow(),
            check_interval_minutes=row["check_interval_minutes"],
            is_active=bool(row["is_active"]),
            change_count=row["change_count"] + (1 if changed else 0),
        )

    def _normalize_content(self, content: str) -> str:
        """Normalize content for comparison by removing dynamic elements."""
        normalized = content
        for pattern in self.IGNORE_PATTERNS:
            normalized = re.sub(pattern, "", normalized, flags=re.IGNORECASE)
        # Remove extra whitespace
        normalized = re.sub(r'\s+', ' ', normalized).strip()
        return normalized

    def _generate_diff_summary(self, old_hash: str, new_hash: str, content: str) -> str:
        """Generate a summary of what changed."""
        # Simple heuristic - can be enhanced with actual diff
        content_len = len(content)
        return f"Content hash changed from {old_hash[:8]}... to {new_hash[:8]}... (length: {content_len} chars)"

    def list_monitors(self) -> list[ChangeDetection]:
        """List all change detection monitors."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM change_monitors ORDER BY created_at DESC").fetchall()

        return [
            ChangeDetection(
                id=row["id"],
                url=row["url"],
                name=row["name"],
                content_hash=row["content_hash"],
                last_hash=row["last_hash"],
                change_detected=bool(row["change_detected"]),
                last_checked=datetime.fromisoformat(row["last_checked"]) if row["last_checked"] else None,
                check_interval_minutes=row["check_interval_minutes"],
                is_active=bool(row["is_active"]),
                change_count=row["change_count"],
                created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
            )
            for row in rows
        ]

    def get_monitor(self, monitor_id: str) -> Optional[ChangeDetection]:
        """Get a specific monitor."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM change_monitors WHERE id = ?", (monitor_id,)).fetchone()

        if not row:
            return None

        return ChangeDetection(
            id=row["id"],
            url=row["url"],
            name=row["name"],
            content_hash=row["content_hash"],
            last_hash=row["last_hash"],
            change_detected=bool(row["change_detected"]),
            last_checked=datetime.fromisoformat(row["last_checked"]) if row["last_checked"] else None,
            check_interval_minutes=row["check_interval_minutes"],
            is_active=bool(row["is_active"]),
            change_count=row["change_count"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
        )

    def get_change_history(self, monitor_id: str, limit: int = 20) -> list[dict]:
        """Get change history for a monitor."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM change_history WHERE monitor_id = ? "
                "ORDER BY checked_at DESC LIMIT ?",
                (monitor_id, limit)
            ).fetchall()

        return [dict(row) for row in rows]
