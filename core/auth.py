"""Enterprise API Authentication - Key management, rate limiting, JWT tokens."""

from __future__ import annotations
import hashlib
import json
import os
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from pathlib import Path

import jwt

from core.models import APIKey, PermissionLevel
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)

JWT_SECRET = os.environ.get("JWT_SECRET", secrets.token_hex(32))
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24


class AuthManager:
    """Enterprise API key management with rate limiting."""

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._rate_limits: dict[str, list[float]] = {}  # key_prefix -> [timestamps]
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    key_hash TEXT NOT NULL UNIQUE,
                    rate_limit INTEGER DEFAULT 60,
                    permission TEXT DEFAULT 'read',
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_used TEXT,
                    request_count INTEGER DEFAULT 0
                )
            """)
            conn.commit()

    def create_key(self, name: str, rate_limit: int = 60,
                   permission: PermissionLevel = PermissionLevel.READ) -> tuple[APIKey, str]:
        """Create a new API key. Returns (key_model, raw_key) - raw_key shown only once."""
        key_id = str(uuid.uuid4())[:12]
        raw_key = f"ask_live_{secrets.token_hex(32)}"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        key_prefix = raw_key[:12]

        api_key = APIKey(
            id=key_id,
            name=name,
            key_prefix=key_prefix,
            key_hash=key_hash,
            rate_limit=rate_limit,
            permission=permission,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO api_keys (id, name, key_prefix, key_hash, rate_limit, "
                "permission, is_active, created_at, last_used, request_count) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (api_key.id, api_key.name, api_key.key_prefix, api_key.key_hash,
                 api_key.rate_limit, api_key.permission.value,
                 1 if api_key.is_active else 0,
                 api_key.created_at.isoformat(), None, 0)
            )
            conn.commit()

        logger.info(f"API key created: {key_id} ({name})")
        return api_key, raw_key

    def validate_key(self, raw_key: str) -> Optional[APIKey]:
        """Validate an API key and return the key model if valid."""
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM api_keys WHERE key_hash = ? AND is_active = 1",
                (key_hash,)
            ).fetchone()

        if not row:
            return None

        api_key = APIKey(
            id=row["id"],
            name=row["name"],
            key_prefix=row["key_prefix"],
            key_hash=row["key_hash"],
            rate_limit=row["rate_limit"],
            permission=PermissionLevel(row["permission"]),
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
            last_used=datetime.fromisoformat(row["last_used"]) if row["last_used"] else None,
            request_count=row["request_count"],
        )

        # Check rate limit
        if not self._check_rate_limit(api_key):
            return None

        # Update last_used and request_count
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "UPDATE api_keys SET last_used = ?, request_count = request_count + 1 WHERE id = ?",
                (datetime.utcnow().isoformat(), api_key.id)
            )
            conn.commit()

        return api_key

    def _check_rate_limit(self, api_key: APIKey) -> bool:
        """Sliding window rate limit check."""
        now = time.time()
        window = 60  # 1 minute

        if api_key.key_prefix not in self._rate_limits:
            self._rate_limits[api_key.key_prefix] = []

        timestamps = self._rate_limits[api_key.key_prefix]
        # Remove old timestamps
        timestamps[:] = [t for t in timestamps if now - t < window]

        if len(timestamps) >= api_key.rate_limit:
            return False

        timestamps.append(now)
        return True

    def revoke_key(self, key_id: str) -> bool:
        """Revoke an API key."""
        with sqlite3.connect(str(self._db_path)) as conn:
            result = conn.execute(
                "UPDATE api_keys SET is_active = 0 WHERE id = ?", (key_id,)
            )
            conn.commit()
            return result.rowcount > 0

    def rotate_key(self, key_id: str) -> Optional[tuple[APIKey, str]]:
        """Rotate an API key - revoke old, create new with same settings."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()

        if not row:
            return None

        # Revoke old key
        self.revoke_key(key_id)

        # Create new with same settings
        return self.create_key(
            name=f"{row['name']} (rotated)",
            rate_limit=row["rate_limit"],
            permission=PermissionLevel(row["permission"]),
        )

    def list_keys(self) -> list[APIKey]:
        """List all API keys (without hashes)."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM api_keys ORDER BY created_at DESC").fetchall()

        return [
            APIKey(
                id=row["id"],
                name=row["name"],
                key_prefix=row["key_prefix"],
                key_hash="",  # Never expose hash
                rate_limit=row["rate_limit"],
                permission=PermissionLevel(row["permission"]),
                is_active=bool(row["is_active"]),
                created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
                last_used=datetime.fromisoformat(row["last_used"]) if row["last_used"] else None,
                request_count=row["request_count"],
            )
            for row in rows
        ]

    def get_key(self, key_id: str) -> Optional[APIKey]:
        """Get a specific API key."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()

        if not row:
            return None

        return APIKey(
            id=row["id"],
            name=row["name"],
            key_prefix=row["key_prefix"],
            key_hash="",
            rate_limit=row["rate_limit"],
            permission=PermissionLevel(row["permission"]),
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
            last_used=datetime.fromisoformat(row["last_used"]) if row["last_used"] else None,
            request_count=row["request_count"],
        )

    @staticmethod
    def generate_jwt_token(api_key: APIKey) -> str:
        """Generate a JWT token for session-based auth."""
        payload = {
            "key_id": api_key.id,
            "permission": api_key.permission.value,
            "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRY_HOURS),
            "iat": datetime.now(timezone.utc),
        }
        return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    @staticmethod
    def validate_jwt_token(token: str) -> Optional[dict]:
        """Validate a JWT token."""
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
            return payload
        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None
