"""Enterprise Job Scheduler - Cron-based recurring scraping with APScheduler."""

from __future__ import annotations
import asyncio
import json
import sqlite3
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.date import DateTrigger
from core.models import ScheduleConfig, ScheduleState, ScrapeRequest
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class JobScheduler:
    """Enterprise cron-based job scheduler with persistence."""

    def __init__(self, orchestrator=None):
        self.settings = get_settings()
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        self._orchestrator = orchestrator
        self._schedules: dict[str, ScheduleConfig] = {}
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    cron_expression TEXT NOT NULL,
                    scrape_request TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'active',
                    last_run TEXT,
                    next_run TEXT,
                    run_count INTEGER DEFAULT 0,
                    fail_count INTEGER DEFAULT 0,
                    last_job_id TEXT,
                    created_at TEXT NOT NULL,
                    timezone TEXT DEFAULT 'UTC'
                )
            """)
            conn.commit()

    async def start(self):
        """Start the scheduler and load persisted schedules."""
        self._load_schedules()
        self._scheduler.start()
        logger.info(f"JobScheduler started with {len(self._schedules)} schedules")

    async def stop(self):
        """Gracefully stop the scheduler."""
        self._scheduler.shutdown(wait=False)
        logger.info("JobScheduler stopped")

    def _load_schedules(self):
        """Load schedules from SQLite and re-register with APScheduler."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM schedules").fetchall()

        for row in rows:
            try:
                schedule = ScheduleConfig(
                    id=row["id"],
                    name=row["name"],
                    cron_expression=row["cron_expression"],
                    scrape_request=ScrapeRequest(**json.loads(row["scrape_request"])),
                    state=ScheduleState(row["state"]),
                    last_run=row["last_run"],
                    next_run=row["next_run"],
                    run_count=row["run_count"],
                    fail_count=row["fail_count"],
                    last_job_id=row["last_job_id"],
                    created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.utcnow(),
                    timezone=row["timezone"] or "UTC",
                )
                self._schedules[schedule.id] = schedule

                if schedule.state == ScheduleState.ACTIVE:
                    self._register_with_apscheduler(schedule)
            except Exception as e:
                logger.error(f"Failed to load schedule {row['id']}: {e}")

    def _register_with_apscheduler(self, schedule: ScheduleConfig):
        """Register a schedule with APScheduler."""
        try:
            job_id = f"schedule_{schedule.id}"
            # Remove existing if any
            if self._scheduler.get_job(job_id):
                self._scheduler.remove_job(job_id)

            parts = schedule.cron_expression.strip().split()
            if len(parts) == 5:
                trigger = CronTrigger(
                    minute=parts[0], hour=parts[1], day=parts[2],
                    month=parts[3], day_of_week=parts[4],
                    timezone=schedule.timezone,
                )
            else:
                # Default: every hour
                trigger = CronTrigger(minute=0, timezone=schedule.timezone)

            self._scheduler.add_job(
                self._execute_schedule,
                trigger=trigger,
                id=job_id,
                args=[schedule.id],
                replace_existing=True,
            )

            # Update next_run
            try:
                job = self._scheduler.get_job(job_id)
                if job and hasattr(job, 'next_run_time') and job.next_run_time:
                    schedule.next_run = job.next_run_time
            except Exception:
                pass

        except Exception as e:
            logger.error(f"Failed to register schedule {schedule.id}: {e}")
            schedule.state = ScheduleState.ERROR

    async def _execute_schedule(self, schedule_id: str):
        """Execute a scheduled job via the orchestrator."""
        schedule = self._schedules.get(schedule_id)
        if not schedule or not self._orchestrator:
            return

        logger.info(f"Executing scheduled job: {schedule.name} ({schedule_id})")

        try:
            request = schedule.scrape_request.model_copy()
            request.schedule_id = schedule_id

            job_id = await self._orchestrator.submit_job(request)

            schedule.last_run = datetime.utcnow()
            schedule.run_count += 1
            schedule.last_job_id = job_id

            self._update_db(schedule)

        except Exception as e:
            logger.error(f"Schedule execution failed: {schedule_id}: {e}")
            schedule.fail_count += 1
            self._update_db(schedule)

    def add_schedule(self, name: str, cron_expression: str,
                     scrape_request: ScrapeRequest,
                     timezone: str = "UTC") -> ScheduleConfig:
        """Create a new scheduled job."""
        schedule_id = str(uuid.uuid4())[:12]
        schedule = ScheduleConfig(
            id=schedule_id,
            name=name,
            cron_expression=cron_expression,
            scrape_request=scrape_request,
            state=ScheduleState.ACTIVE,
            timezone=timezone,
        )

        self._schedules[schedule_id] = schedule
        self._register_with_apscheduler(schedule)
        self._save_to_db(schedule)

        logger.info(f"Schedule created: {schedule_id} - {name}")
        return schedule

    def remove_schedule(self, schedule_id: str) -> bool:
        """Remove a scheduled job."""
        schedule = self._schedules.pop(schedule_id, None)
        if not schedule:
            return False

        job_id = f"schedule_{schedule_id}"
        if self._scheduler.get_job(job_id):
            self._scheduler.remove_job(job_id)

        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            conn.commit()

        return True

    def pause_schedule(self, schedule_id: str) -> bool:
        """Pause a scheduled job."""
        schedule = self._schedules.get(schedule_id)
        if not schedule:
            return False

        schedule.state = ScheduleState.PAUSED
        job_id = f"schedule_{schedule_id}"
        if self._scheduler.get_job(job_id):
            self._scheduler.pause_job(job_id)

        self._update_db(schedule)
        return True

    def resume_schedule(self, schedule_id: str) -> bool:
        """Resume a paused scheduled job."""
        schedule = self._schedules.get(schedule_id)
        if not schedule:
            return False

        schedule.state = ScheduleState.ACTIVE
        job_id = f"schedule_{schedule_id}"
        if self._scheduler.get_job(job_id):
            self._scheduler.resume_job(job_id)
        else:
            self._register_with_apscheduler(schedule)

        self._update_db(schedule)
        return True

    async def trigger_schedule(self, schedule_id: str) -> Optional[str]:
        """Manually trigger a scheduled job."""
        schedule = self._schedules.get(schedule_id)
        if not schedule or not self._orchestrator:
            return None

        request = schedule.scrape_request.model_copy()
        request.schedule_id = schedule_id

        job_id = await self._orchestrator.submit_job(request)
        schedule.last_run = datetime.utcnow()
        schedule.run_count += 1
        self._update_db(schedule)

        return job_id

    def list_schedules(self) -> list[ScheduleConfig]:
        """List all schedules."""
        return list(self._schedules.values())

    def get_schedule(self, schedule_id: str) -> Optional[ScheduleConfig]:
        """Get a specific schedule."""
        return self._schedules.get(schedule_id)

    def validate_cron(self, cron_expression: str) -> bool:
        """Validate a cron expression."""
        try:
            parts = cron_expression.strip().split()
            if len(parts) != 5:
                return False
            # Try to create a trigger to validate
            CronTrigger(
                minute=parts[0], hour=parts[1], day=parts[2],
                month=parts[3], day_of_week=parts[4],
            )
            return True
        except Exception:
            return False

    def _save_to_db(self, schedule: ScheduleConfig):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO schedules "
                "(id, name, cron_expression, scrape_request, state, last_run, next_run, "
                "run_count, fail_count, last_job_id, created_at, timezone) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (schedule.id, schedule.name, schedule.cron_expression,
                 json.dumps(schedule.scrape_request.model_dump(mode="json"), default=str),
                 schedule.state.value,
                 schedule.last_run.isoformat() if schedule.last_run else None,
                 schedule.next_run.isoformat() if schedule.next_run else None,
                 schedule.run_count, schedule.fail_count, schedule.last_job_id,
                 schedule.created_at.isoformat(), schedule.timezone)
            )
            conn.commit()

    def _update_db(self, schedule: ScheduleConfig):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "UPDATE schedules SET state=?, last_run=?, next_run=?, "
                "run_count=?, fail_count=?, last_job_id=? WHERE id=?",
                (schedule.state.value,
                 schedule.last_run.isoformat() if schedule.last_run else None,
                 schedule.next_run.isoformat() if schedule.next_run else None,
                 schedule.run_count, schedule.fail_count, schedule.last_job_id,
                 schedule.id)
            )
            conn.commit()
