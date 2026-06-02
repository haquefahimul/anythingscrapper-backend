"""Enterprise Proxy Pool - Health checking, rotation, geo-targeting."""

from __future__ import annotations
import asyncio
import json
import random
import sqlite3
import time
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

import httpx

from core.models import ProxyConfig, ProxyTier
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class ProxyPool:
    """Advanced proxy pool with health checking and smart rotation."""

    HEALTH_CHECK_URL = "https://httpbin.org/ip"
    HEALTH_CHECK_TIMEOUT = 10
    COOLDOWN_SECONDS = 300  # 5 minutes
    MAX_CONSECUTIVE_FAILURES = 3

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._proxies: dict[str, ProxyConfig] = {}
        self._round_robin_index = 0
        self._client: Optional[httpx.AsyncClient] = None
        self._init_db()
        self._load_proxies()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS proxies (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    proxy_type TEXT NOT NULL DEFAULT 'datacenter',
                    country TEXT DEFAULT '',
                    provider TEXT DEFAULT '',
                    is_healthy INTEGER DEFAULT 1,
                    last_check TEXT,
                    success_rate REAL DEFAULT 1.0,
                    avg_latency_ms REAL DEFAULT 0.0,
                    total_requests INTEGER DEFAULT 0,
                    consecutive_failures INTEGER DEFAULT 0,
                    last_used TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            conn.commit()

    def _load_proxies(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM proxies").fetchall()

        for row in rows:
            proxy = ProxyConfig(
                id=row["id"],
                url=row["url"],
                proxy_type=ProxyTier(row["proxy_type"]),
                country=row["country"],
                provider=row["provider"],
                is_healthy=bool(row["is_healthy"]),
                last_check=datetime.fromisoformat(row["last_check"]) if row["last_check"] else None,
                success_rate=row["success_rate"],
                avg_latency_ms=row["avg_latency_ms"],
                total_requests=row["total_requests"],
                consecutive_failures=row["consecutive_failures"],
                last_used=datetime.fromisoformat(row["last_used"]) if row["last_used"] else None,
                created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
            )
            self._proxies[proxy.id] = proxy

    def add_proxy(self, url: str, proxy_type: ProxyTier = ProxyTier.DATACENTER,
                  country: str = "", provider: str = "") -> ProxyConfig:
        """Add a proxy to the pool."""
        proxy_id = str(uuid.uuid4())[:12]
        proxy = ProxyConfig(
            id=proxy_id,
            url=url,
            proxy_type=proxy_type,
            country=country,
            provider=provider,
            is_healthy=True,
            created_at=datetime.utcnow(),
        )

        self._proxies[proxy_id] = proxy

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO proxies (id, url, proxy_type, country, provider, is_healthy, "
                "last_check, success_rate, avg_latency_ms, total_requests, consecutive_failures, "
                "last_used, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (proxy.id, proxy.url, proxy.proxy_type.value, proxy.country, proxy.provider,
                 1 if proxy.is_healthy else 0, None, 1.0, 0.0, 0, 0, None,
                 proxy.created_at.isoformat())
            )
            conn.commit()

        logger.info(f"Proxy added: {proxy_id} ({proxy_type.value})")
        return proxy

    def remove_proxy(self, proxy_id: str) -> bool:
        """Remove a proxy from the pool."""
        proxy = self._proxies.pop(proxy_id, None)
        if not proxy:
            return False

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("DELETE FROM proxies WHERE id = ?", (proxy_id,))
            conn.commit()

        return True

    def get_proxy(self, strategy: str = "round_robin",
                  target_url: str = "",
                  tier: Optional[ProxyTier] = None,
                  country: str = "") -> Optional[ProxyConfig]:
        """Get a proxy using the specified rotation strategy."""
        candidates = [
            p for p in self._proxies.values()
            if p.is_healthy and (tier is None or p.proxy_type == tier)
        ]

        if not candidates:
            # Fall back to any healthy proxy
            candidates = [p for p in self._proxies.values() if p.is_healthy]

        if not candidates:
            # Fall back to env proxy
            if self.settings.proxy_url:
                return ProxyConfig(
                    id="env_default",
                    url=self.settings.proxy_url,
                    proxy_type=ProxyTier.DATACENTER,
                    is_healthy=True,
                )
            return None

        # Filter by country if specified
        if country:
            country_matches = [p for p in candidates if p.country.lower() == country.lower()]
            if country_matches:
                candidates = country_matches

        # Apply rotation strategy
        if strategy == "random":
            return random.choice(candidates)
        elif strategy == "fastest":
            return min(candidates, key=lambda p: p.avg_latency_ms if p.avg_latency_ms > 0 else float("inf"))
        elif strategy == "least_used":
            return min(candidates, key=lambda p: p.total_requests)
        elif strategy == "geo_targeted" and target_url:
            # Smart geo-targeting based on site demographics
            return self._geo_select(candidates, target_url)
        else:
            # Round robin (default)
            self._round_robin_index = self._round_robin_index % len(candidates)
            proxy = candidates[self._round_robin_index]
            self._round_robin_index += 1
            return proxy

    def _geo_select(self, candidates: list[ProxyConfig], target_url: str) -> ProxyConfig:
        """Select proxy based on target site's expected demographics."""
        # Simplified geo-targeting logic
        domain = target_url.split("//")[-1].split("/")[0].lower() if "://" in target_url else target_url.lower()

        geo_prefs = {
            "linkedin.com": "US",
            "facebook.com": "US",
            "youtube.com": "US",
            "amazon.com": "US",
            "github.com": "US",
            "twitter.com": "US",
            "x.com": "US",
            "reddit.com": "US",
        }

        preferred_country = geo_prefs.get(domain, "")

        if preferred_country:
            matches = [p for p in candidates if p.country.upper() == preferred_country]
            if matches:
                return random.choice(matches)

        return random.choice(candidates)

    def mark_success(self, proxy_id: str, latency_ms: float = 0):
        """Mark a proxy request as successful."""
        proxy = self._proxies.get(proxy_id)
        if not proxy:
            return

        proxy.consecutive_failures = 0
        proxy.total_requests += 1
        proxy.success_rate = max(0, 1 - (1 - proxy.success_rate) * 0.9) if proxy.total_requests > 1 else 1.0
        proxy.last_used = datetime.utcnow()

        if latency_ms > 0:
            if proxy.avg_latency_ms == 0:
                proxy.avg_latency_ms = latency_ms
            else:
                proxy.avg_latency_ms = proxy.avg_latency_ms * 0.8 + latency_ms * 0.2

        self._update_db(proxy)

    def mark_failure(self, proxy_id: str):
        """Mark a proxy request as failed."""
        proxy = self._proxies.get(proxy_id)
        if not proxy:
            return

        proxy.consecutive_failures += 1
        proxy.total_requests += 1
        proxy.success_rate = max(0, proxy.success_rate * 0.9)
        proxy.last_used = datetime.utcnow()

        # Auto-disable after consecutive failures
        if proxy.consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
            proxy.is_healthy = False
            logger.warning(f"Proxy {proxy_id} disabled after {proxy.consecutive_failures} consecutive failures")

        self._update_db(proxy)

    async def health_check_all(self) -> dict:
        """Check health of all proxies."""
        results = {"checked": 0, "healthy": 0, "unhealthy": 0, "recovered": 0}

        for proxy_id, proxy in list(self._proxies.items()):
            is_healthy = await self._check_one(proxy)
            results["checked"] += 1

            was_unhealthy = not proxy.is_healthy
            proxy.is_healthy = is_healthy
            proxy.last_check = datetime.utcnow()

            if is_healthy:
                results["healthy"] += 1
                if was_unhealthy:
                    results["recovered"] += 1
                    proxy.consecutive_failures = 0
            else:
                results["unhealthy"] += 1

            self._update_db(proxy)

        logger.info(f"Proxy health check: {results}")
        return results

    async def _check_one(self, proxy: ProxyConfig) -> bool:
        """Check a single proxy's health."""
        try:
            async with httpx.AsyncClient(
                proxy=proxy.url,
                timeout=self.HEALTH_CHECK_TIMEOUT,
            ) as client:
                start = time.time()
                response = await client.get(self.HEALTH_CHECK_URL)
                latency = (time.time() - start) * 1000

                if response.status_code == 200:
                    proxy.avg_latency_ms = latency
                    return True
        except Exception:
            pass
        return False

    def list_proxies(self) -> list[ProxyConfig]:
        """List all proxies."""
        return list(self._proxies.values())

    def get_proxy_by_id(self, proxy_id: str) -> Optional[ProxyConfig]:
        """Get a specific proxy."""
        return self._proxies.get(proxy_id)

    def get_stats(self) -> dict:
        """Get proxy pool statistics."""
        proxies = list(self._proxies.values())
        return {
            "total": len(proxies),
            "healthy": sum(1 for p in proxies if p.is_healthy),
            "unhealthy": sum(1 for p in proxies if not p.is_healthy),
            "by_type": {
                tier.value: sum(1 for p in proxies if p.proxy_type == tier)
                for tier in ProxyTier
            },
            "avg_latency_ms": sum(p.avg_latency_ms for p in proxies if p.avg_latency_ms > 0) /
                              max(1, sum(1 for p in proxies if p.avg_latency_ms > 0)),
            "avg_success_rate": sum(p.success_rate for p in proxies) / max(1, len(proxies)),
        }

    def _update_db(self, proxy: ProxyConfig):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "UPDATE proxies SET is_healthy=?, last_check=?, success_rate=?, "
                "avg_latency_ms=?, total_requests=?, consecutive_failures=?, last_used=? "
                "WHERE id=?",
                (1 if proxy.is_healthy else 0,
                 proxy.last_check.isoformat() if proxy.last_check else None,
                 proxy.success_rate, proxy.avg_latency_ms,
                 proxy.total_requests, proxy.consecutive_failures,
                 proxy.last_used.isoformat() if proxy.last_used else None,
                 proxy.id)
            )
            conn.commit()
