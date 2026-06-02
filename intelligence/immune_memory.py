"""Immune memory - learning from blocks, remembering successful strategies."""

from __future__ import annotations
import json
import sqlite3
import hashlib
from datetime import datetime, timedelta
from typing import Optional
from pathlib import Path
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class ImmuneMemory:
    """Memory cells — remember what worked, deploy instantly on re-encounter."""

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        """Initialize SQLite storage for immune memory."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS immune_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    site TEXT NOT NULL,
                    anti_bot_type TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    success INTEGER NOT NULL DEFAULT 0,
                    confidence REAL NOT NULL DEFAULT 0.5,
                    details TEXT DEFAULT '{}',
                    antigen_signature TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    success_count INTEGER DEFAULT 0,
                    fail_count INTEGER DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_site ON immune_memory(site)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_anti_bot ON immune_memory(anti_bot_type)
            """)
            conn.commit()

    def record(self, site: str, anti_bot_type: str, strategy_id: str,
               strategy_name: str, success: bool, details: dict = None):
        """Create or update a memory entry from a scrape encounter."""
        now = datetime.utcnow().isoformat()
        antigen_signature = self._make_signature(site, anti_bot_type)

        with sqlite3.connect(str(self._db_path)) as conn:
            # Check if entry exists
            existing = conn.execute(
                "SELECT id, confidence, success_count, fail_count FROM immune_memory "
                "WHERE site = ? AND strategy_id = ?",
                (site, strategy_id)
            ).fetchone()

            if existing:
                entry_id, confidence, success_count, fail_count = existing
                if success:
                    confidence = min(1.0, confidence + 0.1)
                    success_count += 1
                else:
                    confidence = max(0.0, confidence - 0.15)
                    fail_count += 1

                # Time decay
                confidence *= self.settings.memory_decay_rate

                conn.execute(
                    "UPDATE immune_memory SET confidence = ?, success_count = ?, "
                    "fail_count = ?, last_seen = ?, success = ? WHERE id = ?",
                    (confidence, success_count, fail_count, now, 1 if success else 0, entry_id)
                )
            else:
                confidence = 0.8 if success else 0.3
                conn.execute(
                    "INSERT INTO immune_memory (site, anti_bot_type, strategy_id, strategy_name, "
                    "success, confidence, details, antigen_signature, created_at, last_seen, "
                    "success_count, fail_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (site, anti_bot_type, strategy_id, strategy_name,
                     1 if success else 0, confidence, json.dumps(details or {}),
                     json.dumps(antigen_signature), now, now,
                     1 if success else 0, 0 if success else 1)
                )

            conn.commit()

    def lookup(self, site: str = "", anti_bot_type: str = "") -> list[dict]:
        """Secondary immune response — instant recall."""
        results = []

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row

            # Site-specific memory (highest confidence)
            if site:
                rows = conn.execute(
                    "SELECT * FROM immune_memory WHERE site = ? "
                    "ORDER BY confidence DESC LIMIT 10",
                    (site,)
                ).fetchall()
                for row in rows:
                    results.append(dict(row))

            # Defense-type memory (cross-reactive)
            if anti_bot_type and not results:
                rows = conn.execute(
                    "SELECT * FROM immune_memory WHERE anti_bot_type = ? "
                    "ORDER BY confidence DESC LIMIT 10",
                    (anti_bot_type,)
                ).fetchall()
                for row in rows:
                    results.append(dict(row))

        return sorted(results, key=lambda x: x.get("confidence", 0), reverse=True)

    def get_best_strategy(self, site: str, anti_bot_type: str = "") -> Optional[dict]:
        """Get the best known strategy for a site/anti-bot combo."""
        entries = self.lookup(site, anti_bot_type)
        if entries and entries[0].get("confidence", 0) > 0.5:
            return entries[0]
        return None

    def decay_all(self):
        """Apply time decay to all entries (call periodically)."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                f"UPDATE immune_memory SET confidence = confidence * {self.settings.memory_decay_rate}"
            )
            conn.commit()

    def get_stats(self) -> dict:
        """Get memory statistics."""
        with sqlite3.connect(str(self._db_path)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM immune_memory").fetchone()[0]
            high_conf = conn.execute(
                "SELECT COUNT(*) FROM immune_memory WHERE confidence > 0.7"
            ).fetchone()[0]
            recent = conn.execute(
                "SELECT COUNT(*) FROM immune_memory WHERE last_seen > ?",
                ((datetime.utcnow() - timedelta(days=7)).isoformat(),)
            ).fetchone()[0]
            return {
                "total_entries": total,
                "high_confidence": high_conf,
                "recently_used": recent,
            }

    def _make_signature(self, site: str, anti_bot_type: str) -> dict:
        """Create a signature for cross-reactivity matching."""
        return {
            "domain_parts": site.split(".")[-2:] if "." in site else [site],
            "anti_bot": anti_bot_type,
            "hash": hashlib.md5(f"{site}:{anti_bot_type}".encode()).hexdigest()[:8],
        }
