"""Enterprise Analytics Engine - Track performance, trends, and insights."""

from __future__ import annotations
import json
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Optional
from pathlib import Path

from core.models import AnalyticsEvent, AnalyticsEventType
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class AnalyticsEngine:
    """Comprehensive analytics with time-series tracking and insights."""

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._start_time = datetime.utcnow()
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS analytics_events (
                    id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    site TEXT DEFAULT '',
                    anti_bot_type TEXT DEFAULT '',
                    browser_type TEXT DEFAULT '',
                    duration_ms REAL DEFAULT 0,
                    success INTEGER DEFAULT 1,
                    strategy_id TEXT DEFAULT '',
                    proxy_type TEXT DEFAULT '',
                    timestamp TEXT NOT NULL,
                    metadata TEXT DEFAULT '{}'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_analytics_event_type ON analytics_events(event_type)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_analytics_timestamp ON analytics_events(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_analytics_site ON analytics_events(site)
            """)
            conn.commit()

    def record_event(self, event_type: AnalyticsEventType, site: str = "",
                     anti_bot_type: str = "", browser_type: str = "",
                     duration_ms: float = 0, success: bool = True,
                     strategy_id: str = "", proxy_type: str = "",
                     metadata: dict = None):
        """Record an analytics event."""
        event = AnalyticsEvent(
            id=str(uuid.uuid4())[:12],
            event_type=event_type,
            site=site,
            anti_bot_type=anti_bot_type,
            browser_type=browser_type,
            duration_ms=duration_ms,
            success=success,
            strategy_id=strategy_id,
            proxy_type=proxy_type,
            timestamp=datetime.utcnow(),
            metadata=metadata or {},
        )

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO analytics_events (id, event_type, site, anti_bot_type, "
                "browser_type, duration_ms, success, strategy_id, proxy_type, "
                "timestamp, metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.id, event.event_type.value, event.site, event.anti_bot_type,
                 event.browser_type, event.duration_ms,
                 1 if event.success else 0, event.strategy_id, event.proxy_type,
                 event.timestamp.isoformat(),
                 json.dumps(event.metadata, default=str))
            )
            conn.commit()

    def get_overview(self) -> dict:
        """Get global analytics overview."""
        with sqlite3.connect(str(self._db_path)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM analytics_events").fetchone()[0]
            successes = conn.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE success = 1"
            ).fetchone()[0]
            failures = conn.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE success = 0"
            ).fetchone()[0]
            avg_duration = conn.execute(
                "SELECT AVG(duration_ms) FROM analytics_events WHERE duration_ms > 0"
            ).fetchone()[0] or 0
            blocks = conn.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type = 'block.detected'"
            ).fetchone()[0]
            last_24h = conn.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE timestamp > ?",
                ((datetime.utcnow() - timedelta(hours=24)).isoformat(),)
            ).fetchone()[0]
            last_7d = conn.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE timestamp > ?",
                ((datetime.utcnow() - timedelta(days=7)).isoformat(),)
            ).fetchone()[0]

        uptime = (datetime.utcnow() - self._start_time).total_seconds()

        return {
            "total_events": total,
            "success_rate": successes / max(1, successes + failures),
            "avg_duration_ms": round(avg_duration, 1),
            "total_blocks": blocks,
            "events_last_24h": last_24h,
            "events_last_7d": last_7d,
            "uptime_seconds": uptime,
        }

    def get_site_analytics(self, site: str = "") -> list[dict]:
        """Get analytics per site."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row

            if site:
                rows = conn.execute(
                    "SELECT site, COUNT(*) as total, "
                    "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes, "
                    "AVG(duration_ms) as avg_duration "
                    "FROM analytics_events WHERE site = ? GROUP BY site",
                    (site,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT site, COUNT(*) as total, "
                    "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes, "
                    "AVG(duration_ms) as avg_duration "
                    "FROM analytics_events GROUP BY site ORDER BY total DESC LIMIT 20"
                ).fetchall()

        return [
            {
                "site": row["site"],
                "total_requests": row["total"],
                "success_rate": row["successes"] / max(1, row["total"]),
                "avg_duration_ms": round(row["avg_duration"] or 0, 1),
            }
            for row in rows
        ]

    def get_trend_data(self, period: str = "daily", days: int = 7) -> list[dict]:
        """Get time-series data for trends."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row

            since = (datetime.utcnow() - timedelta(days=days)).isoformat()

            if period == "hourly":
                fmt = "%Y-%m-%dT%H"
            else:
                fmt = "%Y-%m-%d"

            rows = conn.execute(
                f"SELECT strftime('{fmt}', timestamp) as period, "
                "COUNT(*) as total, "
                "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes, "
                "AVG(duration_ms) as avg_duration "
                "FROM analytics_events WHERE timestamp > ? "
                "GROUP BY period ORDER BY period",
                (since,)
            ).fetchall()

        return [
            {
                "period": row["period"],
                "total": row["total"],
                "successes": row["successes"],
                "success_rate": row["successes"] / max(1, row["total"]),
                "avg_duration_ms": round(row["avg_duration"] or 0, 1),
            }
            for row in rows
        ]

    def get_strategy_performance(self) -> list[dict]:
        """Get performance metrics per strategy."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT strategy_id, COUNT(*) as total, "
                "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes, "
                "AVG(duration_ms) as avg_duration "
                "FROM analytics_events WHERE strategy_id != '' "
                "GROUP BY strategy_id ORDER BY successes DESC LIMIT 20"
            ).fetchall()

        return [
            {
                "strategy_id": row["strategy_id"],
                "total_uses": row["total"],
                "successes": row["successes"],
                "success_rate": row["successes"] / max(1, row["total"]),
                "avg_duration_ms": round(row["avg_duration"] or 0, 1),
            }
            for row in rows
        ]

    def get_anti_bot_stats(self) -> list[dict]:
        """Get anti-bot encounter statistics."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT anti_bot_type, COUNT(*) as total, "
                "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes "
                "FROM analytics_events WHERE anti_bot_type != '' "
                "GROUP BY anti_bot_type ORDER BY total DESC"
            ).fetchall()

        return [
            {
                "anti_bot_type": row["anti_bot_type"],
                "encounters": row["total"],
                "successes": row["successes"],
                "success_rate": row["successes"] / max(1, row["total"]),
            }
            for row in rows
        ]

    def get_browser_comparison(self) -> list[dict]:
        """Get browser engine success rate comparison."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT browser_type, COUNT(*) as total, "
                "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) as successes, "
                "AVG(duration_ms) as avg_duration "
                "FROM analytics_events WHERE browser_type != '' "
                "GROUP BY browser_type"
            ).fetchall()

        return [
            {
                "browser_type": row["browser_type"],
                "total": row["total"],
                "successes": row["successes"],
                "success_rate": row["successes"] / max(1, row["total"]),
                "avg_duration_ms": round(row["avg_duration"] or 0, 1),
            }
            for row in rows
        ]

    def export_analytics(self, format: str = "json") -> str:
        """Export all analytics data."""
        data = {
            "overview": self.get_overview(),
            "sites": self.get_site_analytics(),
            "trends": self.get_trend_data(),
            "strategies": self.get_strategy_performance(),
            "anti_bot": self.get_anti_bot_stats(),
            "browsers": self.get_browser_comparison(),
        }

        if format == "json":
            return json.dumps(data, indent=2, default=str)
        else:
            # CSV format
            lines = ["category,metric,value"]
            for key, val in data.items():
                if isinstance(val, dict):
                    for k, v in val.items():
                        lines.append(f"{key},{k},{v}")
                elif isinstance(val, list):
                    for item in val:
                        for k, v in item.items():
                            lines.append(f"{key},{k},{v}")
            return "\n".join(lines)
