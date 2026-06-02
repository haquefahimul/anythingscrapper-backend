"""Enterprise Webhook System - Event notifications with retry and HMAC signing."""

from __future__ import annotations
import asyncio
import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

import httpx

from core.models import WebhookConfig, WebhookEvent
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class WebhookManager:
    """Enterprise webhook delivery with HMAC signing and retry logic."""

    MAX_RETRIES = 3
    RETRY_DELAYS = [1, 5, 15]  # seconds
    TIMEOUT_SECONDS = 10
    MAX_HISTORY = 100

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._client: Optional[httpx.AsyncClient] = None
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS webhooks (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    events TEXT NOT NULL DEFAULT '[]',
                    secret TEXT NOT NULL,
                    is_active INTEGER DEFAULT 1,
                    last_triggered TEXT,
                    success_count INTEGER DEFAULT 0,
                    fail_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS webhook_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    webhook_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status_code INTEGER,
                    response_body TEXT,
                    attempts INTEGER DEFAULT 0,
                    delivered_at TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            conn.commit()

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.TIMEOUT_SECONDS)
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    def create_webhook(self, name: str, url: str,
                       events: list[WebhookEvent],
                       secret: str = "") -> WebhookConfig:
        """Create a new webhook."""
        webhook_id = str(uuid.uuid4())[:12]
        if not secret:
            import secrets as sec
            secret = f"whsec_{sec.token_hex(24)}"

        webhook = WebhookConfig(
            id=webhook_id,
            name=name,
            url=url,
            events=events,
            secret=secret,
            is_active=True,
            created_at=datetime.utcnow(),
        )

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO webhooks (id, name, url, events, secret, is_active, "
                "last_triggered, success_count, fail_count, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (webhook.id, webhook.name, webhook.url,
                 json.dumps([e.value for e in webhook.events]),
                 webhook.secret,
                 1 if webhook.is_active else 0,
                 None, 0, 0,
                 webhook.created_at.isoformat())
            )
            conn.commit()

        logger.info(f"Webhook created: {webhook_id} - {name}")
        return webhook

    def delete_webhook(self, webhook_id: str) -> bool:
        """Delete a webhook."""
        with sqlite3.connect(str(self._db_path)) as conn:
            result = conn.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
            conn.execute("DELETE FROM webhook_deliveries WHERE webhook_id = ?", (webhook_id,))
            conn.commit()
            return result.rowcount > 0

    def list_webhooks(self) -> list[WebhookConfig]:
        """List all webhooks."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM webhooks ORDER BY created_at DESC").fetchall()

        return [
            WebhookConfig(
                id=row["id"],
                name=row["name"],
                url=row["url"],
                events=[WebhookEvent(e) for e in json.loads(row["events"])],
                secret="",  # Never expose secret
                is_active=bool(row["is_active"]),
                last_triggered=datetime.fromisoformat(row["last_triggered"]) if row["last_triggered"] else None,
                success_count=row["success_count"],
                fail_count=row["fail_count"],
                created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
            )
            for row in rows
        ]

    async def trigger_event(self, event: WebhookEvent, data: dict):
        """Trigger a webhook event - deliver to all matching webhooks."""
        webhooks = self.list_webhooks()

        for webhook in webhooks:
            if not webhook.is_active:
                continue
            if event not in webhook.events:
                continue

            payload = self._build_payload(event, data)
            asyncio.create_task(self._deliver(webhook, event, payload))

    def _build_payload(self, event: WebhookEvent, data: dict) -> dict:
        """Build webhook payload with signature."""
        payload = {
            "event": event.value,
            "timestamp": datetime.utcnow().isoformat(),
            "data": data,
        }
        return payload

    def _sign_payload(self, payload: dict, secret: str) -> str:
        """HMAC-SHA256 signature for payload verification."""
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        signature = hmac.new(
            secret.encode(), body.encode(), hashlib.sha256
        ).hexdigest()
        return f"sha256={signature}"

    async def _deliver(self, webhook: WebhookConfig, event: WebhookEvent, payload: dict):
        """Deliver webhook with retry logic."""
        # Get the full webhook with secret from DB
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT secret FROM webhooks WHERE id = ?", (webhook.id,)).fetchone()
            if not row:
                return
            secret = row["secret"]

        # Sign payload
        signature = self._sign_payload(payload, secret)
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Signature": signature,
            "X-Webhook-Event": event.value,
            "X-Webhook-ID": webhook.id,
            "User-Agent": "AnythingScraper-Webhook/2.0",
        }

        client = await self._get_client()
        last_error = None
        status_code = 0

        for attempt in range(self.MAX_RETRIES):
            try:
                response = await client.post(
                    webhook.url,
                    json=payload,
                    headers=headers,
                )
                status_code = response.status_code

                if 200 <= status_code < 300:
                    # Success
                    self._record_delivery(webhook.id, event, payload, status_code, "", attempt + 1)
                    self._update_stats(webhook.id, success=True)
                    logger.info(f"Webhook delivered: {webhook.id} -> {event.value}")
                    return

                last_error = f"HTTP {status_code}"

            except Exception as e:
                last_error = str(e)
                status_code = 0

            # Retry with delay
            if attempt < self.MAX_RETRIES - 1:
                await asyncio.sleep(self.RETRY_DELAYS[attempt])

        # All retries failed
        self._record_delivery(webhook.id, event, payload, status_code, last_error or "Unknown error", self.MAX_RETRIES)
        self._update_stats(webhook.id, success=False)
        logger.warning(f"Webhook delivery failed after {self.MAX_RETRIES} attempts: {webhook.id}")

    def _record_delivery(self, webhook_id: str, event: WebhookEvent, payload: dict,
                         status_code: int, error: str, attempts: int):
        """Record delivery attempt in history."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO webhook_deliveries (webhook_id, event, payload, status_code, "
                "response_body, attempts, delivered_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (webhook_id, event.value, json.dumps(payload, default=str),
                 status_code, error, attempts,
                 datetime.utcnow().isoformat(), datetime.utcnow().isoformat())
            )
            # Trim history
            conn.execute(
                "DELETE FROM webhook_deliveries WHERE id NOT IN "
                "(SELECT id FROM webhook_deliveries WHERE webhook_id = ? "
                "ORDER BY created_at DESC LIMIT ?)",
                (webhook_id, self.MAX_HISTORY)
            )
            conn.commit()

    def _update_stats(self, webhook_id: str, success: bool):
        """Update webhook statistics."""
        with sqlite3.connect(str(self._db_path)) as conn:
            if success:
                conn.execute(
                    "UPDATE webhooks SET success_count = success_count + 1, "
                    "last_triggered = ? WHERE id = ?",
                    (datetime.utcnow().isoformat(), webhook_id)
                )
            else:
                conn.execute(
                    "UPDATE webhooks SET fail_count = fail_count + 1, "
                    "last_triggered = ? WHERE id = ?",
                    (datetime.utcnow().isoformat(), webhook_id)
                )
            conn.commit()

    async def test_webhook(self, webhook_id: str) -> dict:
        """Send a test event to a webhook."""
        webhooks = self.list_webhooks()
        webhook = next((w for w in webhooks if w.id == webhook_id), None)
        if not webhook:
            return {"success": False, "error": "Webhook not found"}

        test_payload = {
            "event": "test",
            "timestamp": datetime.utcnow().isoformat(),
            "data": {"message": "Test webhook from AnythingScraper Orchestra"},
        }

        client = await self._get_client()
        try:
            response = await client.post(webhook.url, json=test_payload, timeout=5.0)
            return {
                "success": 200 <= response.status_code < 300,
                "status_code": response.status_code,
                "response": response.text[:500],
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_delivery_history(self, webhook_id: str, limit: int = 20) -> list[dict]:
        """Get delivery history for a webhook."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM webhook_deliveries WHERE webhook_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (webhook_id, limit)
            ).fetchall()

        return [dict(row) for row in rows]
