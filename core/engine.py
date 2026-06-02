"""Main ScrapingOrchestrator - Enterprise SaaS Grade Engine."""

from __future__ import annotations
import asyncio
import json
import time
import uuid
import sqlite3
import random
import hashlib
from datetime import datetime, timezone
from typing import Optional
from pathlib import Path

from core.models import (
    ScrapeRequest, ScrapeResult, CaptureResult, JobStatus, JobState,
    BrowserType, OutputFormat, EvasionStrategy, SystemStats,
    JobPriority, ProxyTier, AnalyticsEventType, WebhookEvent,
    AntiBotType,
)
from core.config import get_settings
from core.lightweight import LightweightScraper
from core.scheduler import JobScheduler
from core.auth import AuthManager
from core.webhooks import WebhookManager
from core.proxy_pool import ProxyPool
from core.analytics import AnalyticsEngine
from core.change_detection import ChangeDetector
from core.schema_extractor import SchemaExtractor
from stealth.identity_manager import IdentityManager
from stealth.fingerprint import FingerprintGenerator
from stealth.anti_detection import detect_anti_bot, DefenseInDepth
from stealth.browser_manager import BrowserPool, StealthPage, BrowserRouter
from stealth.crawlee_scraper import CrawleeScraper
from intelligence.ooda_loop import OODALoop
from intelligence.immune_memory import ImmuneMemory
from intelligence.pheromone import PheromoneCoordinator
from export.formatter import ExportFormatter
from profiles.manager import ProfileManager
from pipeline.processor import DataProcessor
import logging

logger = logging.getLogger(__name__)


class ScrapingOrchestrator:
    """Enterprise orchestration engine - manages jobs, browsers, intelligence, and data flow."""

    def __init__(self):
        self.settings = get_settings()
        self._start_time = time.time()
        self._max_concurrent = 5
        self._active_jobs = 0
        self._running = False
        self.lightweight_scraper = LightweightScraper()
        self._browser_pool = BrowserPool(max_browsers=self._max_concurrent)
        self.crawlee_scraper = CrawleeScraper()
        self.identity_manager = IdentityManager()
        self.profile_manager = ProfileManager()
        self.immune_memory = ImmuneMemory()
        self.pheromone = PheromoneCoordinator()
        self.export_formatter = ExportFormatter()
        self.ooda = OODALoop(memory=self.immune_memory)

        # Enterprise modules
        self.scheduler = JobScheduler(orchestrator=self)
        self.auth_manager = AuthManager()
        self.webhook_manager = WebhookManager()
        self.proxy_pool = ProxyPool()
        self.analytics = AnalyticsEngine()
        self.change_detector = ChangeDetector()
        self.schema_extractor = SchemaExtractor()

        # Job management
        self._jobs: dict[str, JobStatus] = {}
        self._job_queue: list[tuple] = []  # (priority_val, timestamp, job_id, request)
        self._queue_event: asyncio.Event | None = None  # Lazy init in start()
        self._worker_tasks: list[asyncio.Task] = []

        # Database
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

        # Result cache
        self._result_cache: dict[str, tuple[float, ScrapeResult]] = {}
        self._cache_ttl = 300  # 5 minutes

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            # Enable WAL mode for better concurrent access
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    request TEXT DEFAULT '{}',
                    result TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT DEFAULT NULL,
                    completed_at TEXT DEFAULT NULL,
                    error TEXT DEFAULT NULL,
                    retry_count INTEGER DEFAULT 0,
                    scheduled_job INTEGER DEFAULT 0,
                    priority TEXT DEFAULT 'normal',
                    tags TEXT DEFAULT '[]'
                )
            """)
            conn.commit()

    async def start(self):
        """Start the orchestrator and all sub-systems."""
        self._running = True

        # Lazy-init asyncio primitives inside the event loop
        self._queue_event = asyncio.Event()

        # Start enterprise modules
        await self.scheduler.start()

        # Initialize browser pool
        await self._browser_pool.initialize()

        # Start worker pool
        for i in range(self._max_concurrent):
            task = asyncio.create_task(self._job_worker(i))
            self._worker_tasks.append(task)

        # Start periodic tasks
        asyncio.create_task(self._periodic_maintenance())

        logger.info(f"ScrapingOrchestrator started (v2.0, {self._max_concurrent} workers)")

    async def stop(self):
        """Gracefully stop the orchestrator."""
        self._running = False

        # Cancel workers
        for task in self._worker_tasks:
            task.cancel()

        # Stop sub-systems
        await self.scheduler.stop()
        await self.webhook_manager.close()
        await self.lightweight_scraper.close()

        if self._browser_pool:
            await self._browser_pool.shutdown()

        logger.info("ScrapingOrchestrator stopped")

    async def _periodic_maintenance(self):
        """Periodic maintenance tasks."""
        while self._running:
            try:
                # Decay immune memory
                self.immune_memory.decay_all()

                # Proxy health check (every 10 minutes)
                if self.proxy_pool.list_proxies():
                    await self.proxy_pool.health_check_all()

                await asyncio.sleep(600)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Maintenance error: {e}")
                await asyncio.sleep(60)

    async def submit_job(self, request: ScrapeRequest) -> str:
        """Submit a new scrape job with priority queue support."""
        # Check cache
        cache_key = hashlib.md5(
            f"{request.url}:{sorted(request.output_formats)}:{request.browser_type}".encode()
        ).hexdigest()

        if cache_key in self._result_cache:
            cached_time, cached_result = self._result_cache[cache_key]
            if time.time() - cached_time < self._cache_ttl:
                # Return cached result as a new job
                job_id = str(uuid.uuid4())[:12]
                job = JobStatus(
                    id=job_id, url=request.url, status=JobState.COMPLETED,
                    result=cached_result, request=request,
                    priority=request.priority, tags=request.tags,
                )
                self._jobs[job_id] = job
                logger.info(f"Job {job_id} served from cache")
                return job_id

        # Create new job
        job_id = str(uuid.uuid4())[:12]
        job = JobStatus(
            id=job_id, url=request.url, status=JobState.PENDING,
            request=request, priority=request.priority,
            tags=request.tags, scheduled_job=bool(request.schedule_id),
        )
        self._jobs[job_id] = job

        # Priority mapping (lower = higher priority)
        priority_map = {
            JobPriority.CRITICAL: 0,
            JobPriority.HIGH: 1,
            JobPriority.NORMAL: 2,
            JobPriority.LOW: 3,
        }
        priority_val = priority_map.get(request.priority, 2)

        item = (priority_val, time.time(), job_id, request)
        self._job_queue.append(item)
        self._job_queue.sort(key=lambda x: (x[0], x[1]))  # Sort by priority then time
        self._queue_event.set()

        # Save to DB
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT INTO jobs (id, url, status, request, created_at, priority, tags, scheduled_job) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, request.url, JobState.PENDING.value,
                 json.dumps(request.model_dump(mode="json"), default=str),
                 datetime.now(timezone.utc).isoformat(),
                 request.priority.value,
                 json.dumps(request.tags),
                 1 if request.schedule_id else 0)
            )
            conn.commit()

        # Analytics - record job QUEUED (not success yet)
        self.analytics.record_event(
            AnalyticsEventType.STRATEGY_APPLIED,
            site=request.url, metadata={"job_id": job_id, "priority": request.priority.value, "event": "job_queued"}
        )

        # Webhook: job.started
        await self.webhook_manager.trigger_event(
            WebhookEvent.JOB_STARTED,
            {"job_id": job_id, "url": request.url}
        )

        logger.info(f"Job {job_id} submitted: {request.url} (priority: {request.priority.value})")
        return job_id

    async def _job_worker(self, worker_id: int):
        """Worker coroutine that processes jobs from the priority queue."""
        while self._running:
            try:
                if self._job_queue:
                    priority_val, ts, job_id, request = self._job_queue.pop(0)
                    asyncio.create_task(self._execute_job(job_id, request))
                else:
                    self._queue_event.clear()
                    await asyncio.wait_for(self._queue_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.error(f"Worker {worker_id} error: {e}")

    async def _execute_job(self, job_id: str, request: ScrapeRequest):
        """Execute a scrape job with the full enterprise pipeline."""
        job = self._jobs.get(job_id)
        if not job:
            return

        job.status = JobState.RUNNING
        job.started_at = datetime.now(timezone.utc)
        self._update_db(job_id, status=JobState.RUNNING.value,
                        started_at=job.started_at.isoformat())

        start_time = time.time()
        identity = None
        strategy = None
        last_error = None

        try:
            # === ENTERPRISE PIPELINE ===

            # 1. Get site profile
            profile = None
            if request.site_profile:
                profile = self.profile_manager.get_profile(request.site_profile)
            if not profile:
                profile = self.profile_manager.detect_profile(request.url)

            # 2. Select proxy from pool
            proxy_url = request.proxy_url
            proxy_id = None
            if not proxy_url:
                proxy_tier = request.proxy_tier
                proxy = self.proxy_pool.get_proxy(
                    strategy="geo_targeted" if profile and profile.difficulty.value in ("hard", "extreme") else "round_robin",
                    target_url=request.url,
                    tier=ProxyTier(proxy_tier.value) if proxy_tier else None,
                )
                if proxy:
                    proxy_url = proxy.url
                    proxy_id = proxy.id

            # 3. Acquire identity (with chameleon camouflage)
            identity = self.identity_manager.acquire_identity(target_url=request.url)

            # 4. Determine humanize from profile
            humanize = request.humanize
            if humanize is None:
                humanize = profile.humanize if profile else False

            # 5. Execute with retry loop
            max_attempts = request.max_retries
            for attempt in range(max_attempts):
                try:
                    job.retry_count = attempt

                    # Consult pheromone trails for strategy selection
                    pheromone_strategy = self.pheromone.choose_strategy(
                        request.url,
                        ["default", "stealth_cloakbrowser", "stealth_camoufox", "stealth_playwright_chromium_fallback", "stealth_playwright_firefox_fallback"],
                    )

                    # Determine scraping method based on profile/request
                    use_browser = (
                        request.browser_type != BrowserType.AUTO or  # Explicit browser choice
                        (profile and profile.anti_bot != AntiBotType.NONE) or  # Anti-bot detected
                        (profile and profile.difficulty.value in ("hard", "extreme")) or  # Hard sites
                        request.humanize or  # Humanize requires browser
                        request.javascript  # Custom JS requires browser
                    )

                    if use_browser:
                        # Use Crawlee for multi-page crawling
                        if (request.follow_links or request.follow_pagination or request.max_pages > 1) and self.crawlee_scraper.available:
                            result = await self.crawlee_scraper.scrape(request, identity, profile)
                            result.job_id = job_id
                        else:
                            # Single-page browser scraping with BrowserPool
                            difficulty = profile.difficulty.value if profile else "medium"
                            anti_bot = profile.anti_bot.value if profile else ""

                            stealth_page = await self._browser_pool.get_page(
                                identity=identity,
                                browser_type=request.browser_type,
                                humanize=humanize,
                                block_images=request.block_images or (profile.block_images if profile else False),
                                headless=True,
                                difficulty=difficulty,
                                anti_bot=anti_bot,
                                target_url=request.url,
                                proxy_url=proxy_url or "",
                            )
                            try:
                                # Navigate to URL
                                response = await stealth_page.page.goto(
                                    request.url,
                                    wait_until="domcontentloaded",
                                    timeout=request.wait_timeout,
                                )

                                # Wait for selector if specified
                                wait_for = request.wait_for or (profile.wait_for if profile else "body")
                                try:
                                    await stealth_page.page.wait_for_selector(wait_for, timeout=request.wait_timeout)
                                except Exception:
                                    pass

                                # Execute custom JS if provided
                                if request.javascript:
                                    await stealth_page.page.evaluate(request.javascript)

                                # Wait a bit for dynamic content
                                await asyncio.sleep(2)

                                # Extract content
                                html_source = await stealth_page.page.content()
                                title = await stealth_page.page.title()

                                # Build capture result
                                capture = CaptureResult(
                                    url=request.url,
                                    html_source=html_source,
                                    title=title,
                                )

                                # Convert to markdown and text using DataProcessor
                                capture.markdown_content = DataProcessor.to_markdown(capture)
                                capture.text_content = DataProcessor.to_text(capture)

                                # Anti-bot info
                                anti_bot_detected = anti_bot
                                browser_used = stealth_page.browser_engine
                                evasion_strategy = f"stealth_{stealth_page.browser_engine}"

                                # Override with pheromone if available
                                if pheromone_strategy and pheromone_strategy != "default":
                                    evasion_strategy = pheromone_strategy

                                # Build ScrapeResult
                                result = ScrapeResult(
                                    job_id=job_id,
                                    url=request.url,
                                    status="completed",
                                    capture=capture,
                                    browser_used=browser_used,
                                    anti_bot_detected=anti_bot_detected,
                                    evasion_strategy=evasion_strategy,
                                    proxy_used=proxy_url or "",
                                    identity_used=identity.id if identity else None,
                                    attempts=attempt + 1,
                                    total_time_ms=(time.time() - start_time) * 1000,
                                )
                            finally:
                                await self._browser_pool.release_page(stealth_page)
                    else:
                        # Use HTTP-only scraper (lightweight)
                        result = await self.lightweight_scraper.scrape(
                            request=request,
                            identity=identity,
                            profile=profile,
                        )
                        result.job_id = job_id
                        result.identity_used = identity.id if identity else None
                        result.proxy_used = proxy_url or ""
                        result.schedule_id = request.schedule_id
                        result.attempts = attempt + 1

                        # Override with pheromone if available
                        if pheromone_strategy and pheromone_strategy != "default":
                            result.evasion_strategy = pheromone_strategy

                    # 6. Extract schemas
                    if result.capture and result.capture.html_source:
                        schema = self.schema_extractor.extract_from_html(
                            result.capture.html_source, request.url
                        )
                        result.detected_schema = schema.schema_data

                    # 7. Check for changes
                    monitors = self.change_detector.list_monitors()
                    for monitor in monitors:
                        if monitor.url == request.url and result.capture and result.capture.html_source:
                            change = self.change_detector.check_changes(
                                monitor.id, result.capture.html_source
                            )
                            result.change_detected = change.change_detected
                            if change.change_detected:
                                await self.webhook_manager.trigger_event(
                                    WebhookEvent.SITE_CHANGED,
                                    {"url": request.url, "monitor_id": monitor.id}
                                )
                            break

                    # 8. Calculate quality score
                    result.quality_score = self._calculate_quality_score(result)

                    # 9. Success!
                    job.status = JobState.COMPLETED
                    job.result = result
                    job.completed_at = datetime.now(timezone.utc)

                    if identity:
                        self.identity_manager.release_identity(identity.id, success=True)
                    if proxy_id:
                        duration = (time.time() - start_time) * 1000
                        self.proxy_pool.mark_success(proxy_id, duration)

                    # 10. Export
                    if result.capture:
                        exports = await self.export_formatter.export(
                            result.capture, request.output_formats, job_id
                        )
                        result.exports = exports

                    # 11. Record analytics
                    self.analytics.record_event(
                        AnalyticsEventType.SCRAPE_SUCCESS,
                        site=request.url,
                        anti_bot_type=result.anti_bot_detected,
                        browser_type=result.browser_used,
                        duration_ms=(time.time() - start_time) * 1000,
                        success=True,
                        strategy_id=result.evasion_strategy,
                        proxy_type=request.proxy_tier.value,
                    )

                    # 12. Update pheromone trails
                    self.pheromone.deposit(request.url, result.evasion_strategy or "default", True)

                    # 13. Trigger webhooks
                    await self.webhook_manager.trigger_event(
                        WebhookEvent.JOB_COMPLETED,
                        {
                            "job_id": job_id, "url": request.url,
                            "status": "completed",
                            "duration_ms": (time.time() - start_time) * 1000,
                            "exports": list(result.exports.keys()) if result.exports else [],
                        }
                    )

                    # 14. Cache result
                    cache_key = hashlib.md5(
                        f"{request.url}:{sorted(request.output_formats)}:{request.browser_type}".encode()
                    ).hexdigest()
                    self._result_cache[cache_key] = (time.time(), result)

                    # 15. Update DB
                    self._update_db(
                        job_id,
                        status=JobState.COMPLETED.value,
                        result=json.dumps(result.model_dump(mode="json"), default=str),
                        completed_at=job.completed_at.isoformat(),
                    )

                    logger.info(f"Job {job_id} completed in {(time.time()-start_time)*1000:.0f}ms (quality: {result.quality_score:.1f})")
                    return

                except Exception as e:
                    last_error = str(e)
                    logger.warning(f"Job {job_id} attempt {attempt+1}/{max_attempts} failed: {e}")

                    # Record failure
                    if identity:
                        self.identity_manager.release_identity(identity.id, success=False)
                    if proxy_id:
                        self.proxy_pool.mark_failure(proxy_id)

                    # Try new identity
                    identity = self.identity_manager.acquire_identity(target_url=request.url)

                    # Delay before retry with exponential backoff
                    backoff = request.retry_delay * (2 ** attempt) + random.uniform(0, 2)
                    await asyncio.sleep(min(backoff, 60))

                    # Record analytics
                    self.analytics.record_event(
                        AnalyticsEventType.SCRAPE_FAILURE,
                        site=request.url, duration_ms=(time.time() - start_time) * 1000,
                        success=False, metadata={"attempt": attempt + 1, "error": last_error}
                    )

            # All attempts exhausted
            job.status = JobState.FAILED
            job.error = last_error or "All attempts failed"
            job.completed_at = datetime.now(timezone.utc)

            # Release identity on final failure (was leaked before)
            if identity:
                self.identity_manager.release_identity(identity.id, success=False)

            # Record block if 403
            if "403" in (last_error or ""):
                self.analytics.record_event(
                    AnalyticsEventType.BLOCK_DETECTED,
                    site=request.url, metadata={"error": last_error}
                )

            # Trigger webhook
            await self.webhook_manager.trigger_event(
                WebhookEvent.JOB_FAILED,
                {"job_id": job_id, "url": request.url, "error": job.error}
            )

            self._update_db(
                job_id, status=JobState.FAILED.value, error=job.error,
                completed_at=job.completed_at.isoformat(),
            )
            logger.error(f"Job {job_id} failed after {max_attempts} attempts: {job.error}")

        except Exception as e:
            job.status = JobState.FAILED
            job.error = str(e)
            job.completed_at = datetime.now(timezone.utc)
            if identity:
                self.identity_manager.release_identity(identity.id, success=False)
            self._update_db(job_id, status=JobState.FAILED.value, error=str(e))

    def _calculate_quality_score(self, result: ScrapeResult) -> float:
        """Calculate a quality score for the scrape result (0-100)."""
        score = 50.0  # Base score

        if not result.capture:
            return 0.0

        # Content richness
        if result.capture.title:
            score += 10
        if result.capture.description:
            score += 5
        if result.capture.html_source and len(result.capture.html_source) > 500:
            score += 10
        if result.capture.markdown_content and len(result.capture.markdown_content) > 200:
            score += 10
        if result.capture.structured_data:
            score += 15

        # Performance
        if result.total_time_ms < 3000:
            score += 10
        elif result.total_time_ms < 10000:
            score += 5

        # No errors
        if not result.capture.js_errors:
            score += 5
        if not result.error:
            score += 5

        return min(100.0, score)

    async def cancel_job(self, job_id: str) -> bool:
        """Cancel a running job."""
        if job_id in self._jobs:
            job = self._jobs[job_id]
            if job.status in (JobState.PENDING, JobState.RUNNING):
                job.status = JobState.CANCELLED
                self._update_db(job_id, status=JobState.CANCELLED.value)
                return True
        return False

    async def retry_job(self, job_id: str) -> Optional[str]:
        """Retry a failed job."""
        job = self._jobs.get(job_id)
        if not job or job.status != JobState.FAILED:
            return None

        if job.request:
            new_job_id = await self.submit_job(job.request)
            return new_job_id
        return None

    def delete_job(self, job_id: str) -> bool:
        """Delete a job from history."""
        if job_id in self._jobs:
            del self._jobs[job_id]
            with sqlite3.connect(str(self._db_path)) as conn:
                conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
                conn.commit()
            return True
        return False

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        """Get a specific job."""
        return self._jobs.get(job_id)

    def list_jobs(self, limit: int = 50, offset: int = 0,
                  status: Optional[str] = None,
                  sort_by: str = "created_at",
                  sort_order: str = "desc") -> list[JobStatus]:
        """List jobs with filtering and sorting."""
        jobs = list(self._jobs.values())

        if status:
            jobs = [j for j in jobs if j.status.value == status]

        reverse = sort_order == "desc"
        if sort_by == "created_at":
            jobs.sort(key=lambda j: j.created_at, reverse=reverse)
        elif sort_by == "priority":
            priority_map = {JobPriority.CRITICAL: 0, JobPriority.HIGH: 1, JobPriority.NORMAL: 2, JobPriority.LOW: 3}
            jobs.sort(key=lambda j: priority_map.get(j.priority, 2), reverse=not reverse)

        return jobs[offset:offset + limit]

    def get_stats(self) -> SystemStats:
        """Get comprehensive system statistics."""
        jobs = list(self._jobs.values())
        total = len(jobs)
        completed = sum(1 for j in jobs if j.status == JobState.COMPLETED)
        failed = sum(1 for j in jobs if j.status == JobState.FAILED)
        times = [
            (j.completed_at - j.started_at).total_seconds() * 1000
            for j in jobs
            if j.status == JobState.COMPLETED and j.started_at and j.completed_at
        ]
        memory_stats = self.immune_memory.get_stats()
        proxy_stats = self.proxy_pool.get_stats()

        # Calculate site-level success rates
        site_results: dict[str, list[bool]] = {}
        for j in jobs:
            if j.result:
                from urllib.parse import urlparse
                domain = urlparse(j.url).netloc
                if domain not in site_results:
                    site_results[domain] = []
                site_results[domain].append(j.status == JobState.COMPLETED)

        avg_success_by_site = {
            site: sum(results) / len(results)
            for site, results in site_results.items()
        }

        # Anti-bot encounters
        anti_bot_counts: dict[str, int] = {}
        for j in jobs:
            if j.result and j.result.anti_bot_detected:
                ab = j.result.anti_bot_detected
                anti_bot_counts[ab] = anti_bot_counts.get(ab, 0) + 1

        # Browser engine stats
        browser_stats: dict[str, dict] = {}
        for j in jobs:
            if j.result and j.result.browser_used:
                browser = j.result.browser_used
                if browser not in browser_stats:
                    browser_stats[browser] = {"total": 0, "success": 0}
                browser_stats[browser]["total"] += 1
                if j.status == JobState.COMPLETED:
                    browser_stats[browser]["success"] += 1

        # 24h jobs
        now = datetime.now(timezone.utc)
        jobs_24h = sum(1 for j in jobs if j.created_at and (now - j.created_at).total_seconds() < 86400)
        jobs_7d = sum(1 for j in jobs if j.created_at and (now - j.created_at).total_seconds() < 604800)

        # Total data scraped (rough estimate) - with null safety
        total_data = sum(
            len(j.result.capture.html_source) + len(j.result.capture.markdown_content)
            for j in jobs if j.result and j.result.capture and j.result.capture.html_source
        ) / (1024 * 1024)  # MB

        return SystemStats(
            total_jobs=total,
            completed_jobs=completed,
            failed_jobs=failed,
            success_rate=completed / total if total > 0 else 0.0,
            avg_time_ms=sum(times) / len(times) if times else 0.0,
            active_browsers=self._active_jobs,
            memory_strategies=memory_stats.get("total_entries", 0),
            identities_pool_size=self.identity_manager.pool_size,
            avg_success_rate_by_site=avg_success_by_site,
            proxy_health=proxy_stats,
            active_schedules=len(self.scheduler.list_schedules()),
            uptime_seconds=time.time() - self._start_time,
            version="2.0.0",
            total_data_scraped_mb=round(total_data, 2),
            jobs_last_24h=jobs_24h,
            jobs_last_7d=jobs_7d,
            anti_bot_encounters=anti_bot_counts,
            browser_engine_stats=browser_stats,
        )

    # Whitelist of allowed column names to prevent SQL injection
    _allowed_db_columns = {
        'status', 'result', 'started_at', 'completed_at', 'error',
        'retry_count', 'scheduled_job', 'priority', 'tags',
    }

    def _update_db(self, job_id: str, **kwargs):
        # Filter to only allowed column names (SQL injection prevention)
        safe_kwargs = {k: v for k, v in kwargs.items() if k in self._allowed_db_columns}
        if not safe_kwargs:
            return
        with sqlite3.connect(str(self._db_path)) as conn:
            sets = ", ".join(f"{k} = ?" for k in safe_kwargs.keys())
            values = list(safe_kwargs.values()) + [job_id]
            conn.execute(f"UPDATE jobs SET {sets} WHERE id = ?", values)
            conn.commit()
