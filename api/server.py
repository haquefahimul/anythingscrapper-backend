"""FastAPI REST API for AnythingScraper Orchestra - Enterprise SaaS Grade."""

from __future__ import annotations
import asyncio
import json
import time
from typing import Optional
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from datetime import datetime

from core.models import (
    ScrapeRequest, ScrapeResult, JobStatus, JobState,
    SiteProfile, FingerprintIdentity, SystemStats, PaginatedResponse,
    OutputFormat, BrowserType, Difficulty, AntiBotType,
    ProxyTier, JobPriority, ScheduleState, WebhookEvent, PermissionLevel,
)
from core.engine import ScrapingOrchestrator
from core.auth import AuthManager
from stealth.fingerprint import FingerprintGenerator
from core.config import get_settings

# Global orchestrator
orchestrator: Optional[ScrapingOrchestrator] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage orchestrator lifecycle."""
    global orchestrator
    orchestrator = ScrapingOrchestrator()
    await orchestrator.start()
    yield
    await orchestrator.stop()


app = FastAPI(
    title="AnythingScraper Orchestra",
    description="Enterprise AI Scraping Orchestra with adaptive intelligence, stealth browsers, MCP support, scheduling, analytics, and webhook integrations",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# Authentication Endpoints
# ============================================================

@app.post("/api/auth/keys")
async def create_api_key(name: str = "Default", rate_limit: int = 60, permission: str = "read"):
    """Create a new API key."""
    api_key, raw_key = orchestrator.auth_manager.create_key(
        name=name, rate_limit=rate_limit,
        permission=PermissionLevel(permission)
    )
    return {**api_key.model_dump(mode="json"), "key": raw_key}


@app.get("/api/auth/keys")
async def list_api_keys():
    """List all API keys."""
    return [k.model_dump(mode="json") for k in orchestrator.auth_manager.list_keys()]


@app.delete("/api/auth/keys/{key_id}")
async def revoke_api_key(key_id: str):
    """Revoke an API key."""
    success = orchestrator.auth_manager.revoke_key(key_id)
    if not success:
        raise HTTPException(status_code=404, detail="Key not found")
    return {"status": "revoked", "key_id": key_id}


@app.post("/api/auth/token")
async def get_jwt_token(key: str):
    """Get JWT token using API key."""
    api_key = orchestrator.auth_manager.validate_key(key)
    if not api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")
    token = AuthManager.generate_jwt_token(api_key)
    return {"token": token, "expires_in": 86400}


# ============================================================
# Scrape Endpoints
# ============================================================

@app.post("/api/scrape")
async def create_scrape_job(request: ScrapeRequest):
    """Submit a new scrape job."""
    job_id = await orchestrator.submit_job(request)
    return {"job_id": job_id, "status": "pending", "url": request.url}


@app.post("/api/scrape/sync")
async def scrape_sync(request: ScrapeRequest):
    """Synchronous scrape - wait for result (max 120s)."""
    job_id = await orchestrator.submit_job(request)
    start = time.time()
    timeout = 120

    while time.time() - start < timeout:
        job = orchestrator.get_job(job_id)
        if job and job.status in (JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED):
            return job.model_dump(mode="json")
        await asyncio.sleep(0.5)

    return {"job_id": job_id, "status": "timeout", "url": request.url}


@app.get("/api/jobs")
async def list_jobs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: Optional[str] = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
):
    """List all scrape jobs with filtering and sorting."""
    jobs = orchestrator.list_jobs(limit=limit, offset=offset, status=status,
                                   sort_by=sort_by, sort_order=sort_order)
    return [j.model_dump(mode="json") for j in jobs]


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    """Get a job's status and result."""
    job = orchestrator.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.model_dump(mode="json")


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    """Cancel a running job."""
    success = await orchestrator.cancel_job(job_id)
    if not success:
        raise HTTPException(status_code=400, detail="Cannot cancel job")
    return {"status": "cancelled", "job_id": job_id}


@app.post("/api/jobs/{job_id}/retry")
async def retry_job(job_id: str):
    """Retry a failed job."""
    new_job_id = await orchestrator.retry_job(job_id)
    if not new_job_id:
        raise HTTPException(status_code=400, detail="Cannot retry job")
    return {"status": "retried", "original_job_id": job_id, "new_job_id": new_job_id}


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str):
    """Delete a job from history."""
    success = orchestrator.delete_job(job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "deleted", "job_id": job_id}


@app.get("/api/jobs/{job_id}/exports")
async def list_exports(job_id: str):
    """List export files for a job."""
    job = orchestrator.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    exports = job.result.exports if job.result else {}
    return {"job_id": job_id, "exports": exports}


# ============================================================
# Schedule Endpoints
# ============================================================

@app.post("/api/schedules")
async def create_schedule(
    name: str, cron_expression: str, url: str,
    output_formats: list[str] = ["html", "markdown"],
    browser_type: str = "auto",
    timezone: str = "UTC",
):
    """Create a new scheduled job."""
    if not orchestrator.scheduler.validate_cron(cron_expression):
        raise HTTPException(status_code=400, detail="Invalid cron expression")

    request = ScrapeRequest(
        url=url,
        output_formats=[OutputFormat(f) for f in output_formats],
        browser_type=BrowserType(browser_type),
    )
    schedule = orchestrator.scheduler.add_schedule(
        name=name, cron_expression=cron_expression,
        scrape_request=request, timezone=timezone,
    )
    return schedule.model_dump(mode="json")


@app.get("/api/schedules")
async def list_schedules():
    """List all schedules."""
    schedules = orchestrator.scheduler.list_schedules()
    return [s.model_dump(mode="json") for s in schedules]


@app.get("/api/schedules/{schedule_id}")
async def get_schedule(schedule_id: str):
    """Get a specific schedule."""
    schedule = orchestrator.scheduler.get_schedule(schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return schedule.model_dump(mode="json")


@app.delete("/api/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str):
    """Delete a schedule."""
    success = orchestrator.scheduler.remove_schedule(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return {"status": "deleted", "schedule_id": schedule_id}


@app.post("/api/schedules/{schedule_id}/pause")
async def pause_schedule(schedule_id: str):
    """Pause a schedule."""
    success = orchestrator.scheduler.pause_schedule(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return {"status": "paused", "schedule_id": schedule_id}


@app.post("/api/schedules/{schedule_id}/resume")
async def resume_schedule(schedule_id: str):
    """Resume a paused schedule."""
    success = orchestrator.scheduler.resume_schedule(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return {"status": "resumed", "schedule_id": schedule_id}


@app.post("/api/schedules/{schedule_id}/trigger")
async def trigger_schedule(schedule_id: str):
    """Manually trigger a schedule."""
    job_id = await orchestrator.scheduler.trigger_schedule(schedule_id)
    if not job_id:
        raise HTTPException(status_code=400, detail="Cannot trigger schedule")
    return {"status": "triggered", "schedule_id": schedule_id, "job_id": job_id}


# ============================================================
# Profile Endpoints
# ============================================================

@app.get("/api/profiles")
async def list_profiles():
    """List all site profiles."""
    profiles = orchestrator.profile_manager.list_profiles()
    return [p.model_dump(mode="json") for p in profiles]


@app.post("/api/profiles")
async def create_profile(profile: SiteProfile):
    """Create a new site profile."""
    created = orchestrator.profile_manager.create_profile(profile)
    return created.model_dump(mode="json")


@app.get("/api/profiles/{name}")
async def get_profile(name: str):
    """Get a specific site profile."""
    profile = orchestrator.profile_manager.get_profile(name)
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile.model_dump(mode="json")


@app.get("/api/profiles/detect/{url:path}")
async def detect_profile(url: str):
    """Auto-detect site profile for a URL."""
    if not url.startswith("http"):
        url = f"https://{url}"
    profile = orchestrator.profile_manager.detect_profile(url)
    if profile:
        return profile.model_dump(mode="json")
    return {"detected": False, "url": url}


# ============================================================
# Proxy Endpoints
# ============================================================

@app.post("/api/proxies")
async def add_proxy(
    url: str, proxy_type: str = "datacenter",
    country: str = "", provider: str = "",
):
    """Add a proxy to the pool."""
    proxy = orchestrator.proxy_pool.add_proxy(
        url=url, proxy_type=ProxyTier(proxy_type),
        country=country, provider=provider,
    )
    return proxy.model_dump(mode="json")


@app.get("/api/proxies")
async def list_proxies():
    """List all proxies."""
    proxies = orchestrator.proxy_pool.list_proxies()
    return [p.model_dump(mode="json") for p in proxies]


@app.delete("/api/proxies/{proxy_id}")
async def remove_proxy(proxy_id: str):
    """Remove a proxy from the pool."""
    success = orchestrator.proxy_pool.remove_proxy(proxy_id)
    if not success:
        raise HTTPException(status_code=404, detail="Proxy not found")
    return {"status": "removed", "proxy_id": proxy_id}


@app.post("/api/proxies/health-check")
async def health_check_proxies():
    """Trigger proxy health check."""
    results = await orchestrator.proxy_pool.health_check_all()
    return results


@app.get("/api/proxies/stats")
async def proxy_stats():
    """Get proxy pool statistics."""
    return orchestrator.proxy_pool.get_stats()


# ============================================================
# Webhook Endpoints
# ============================================================

@app.post("/api/webhooks")
async def create_webhook(
    name: str, url: str,
    events: list[str] = ["job.completed", "job.failed"],
):
    """Create a new webhook."""
    webhook = orchestrator.webhook_manager.create_webhook(
        name=name, url=url,
        events=[WebhookEvent(e) for e in events],
    )
    return webhook.model_dump(mode="json")


@app.get("/api/webhooks")
async def list_webhooks():
    """List all webhooks."""
    webhooks = orchestrator.webhook_manager.list_webhooks()
    return [w.model_dump(mode="json") for w in webhooks]


@app.delete("/api/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str):
    """Delete a webhook."""
    success = orchestrator.webhook_manager.delete_webhook(webhook_id)
    if not success:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return {"status": "deleted", "webhook_id": webhook_id}


@app.post("/api/webhooks/{webhook_id}/test")
async def test_webhook(webhook_id: str):
    """Test a webhook."""
    result = await orchestrator.webhook_manager.test_webhook(webhook_id)
    return result


# ============================================================
# Analytics Endpoints
# ============================================================

@app.get("/api/analytics/overview")
async def analytics_overview():
    """Get global analytics overview."""
    return orchestrator.analytics.get_overview()


@app.get("/api/analytics/sites")
async def analytics_sites(site: str = ""):
    """Get per-site analytics."""
    return orchestrator.analytics.get_site_analytics(site)


@app.get("/api/analytics/trends")
async def analytics_trends(period: str = "daily", days: int = 7):
    """Get time-series trend data."""
    return orchestrator.analytics.get_trend_data(period, days)


@app.get("/api/analytics/strategies")
async def analytics_strategies():
    """Get strategy performance metrics."""
    return orchestrator.analytics.get_strategy_performance()


@app.get("/api/analytics/anti-bot")
async def analytics_anti_bot():
    """Get anti-bot encounter statistics."""
    return orchestrator.analytics.get_anti_bot_stats()


# ============================================================
# Monitor Endpoints
# ============================================================

@app.get("/api/monitors")
async def list_monitors():
    """List all change monitors."""
    monitors = orchestrator.change_detector.list_monitors()
    return [m.model_dump(mode="json") for m in monitors]


@app.post("/api/monitors")
async def create_monitor(url: str, name: str = "", check_interval_minutes: int = 60):
    """Create a change detection monitor."""
    monitor = orchestrator.change_detector.add_monitor(url, name, check_interval_minutes)
    return monitor.model_dump(mode="json")


@app.delete("/api/monitors/{monitor_id}")
async def delete_monitor(monitor_id: str):
    """Delete a change monitor."""
    success = orchestrator.change_detector.remove_monitor(monitor_id)
    if not success:
        raise HTTPException(status_code=404, detail="Monitor not found")
    return {"status": "deleted", "monitor_id": monitor_id}


@app.get("/api/monitors/{monitor_id}/changes")
async def monitor_changes(monitor_id: str, limit: int = 20):
    """Get change history for a monitor."""
    return orchestrator.change_detector.get_change_history(monitor_id, limit)


# ============================================================
# Fingerprint Endpoints
# ============================================================

@app.get("/api/fingerprints")
async def list_fingerprints():
    """List all fingerprint identities."""
    identities = orchestrator.identity_manager.list_identities()
    return [i.model_dump(mode="json") for i in identities]


@app.post("/api/fingerprints/generate")
async def generate_fingerprint(
    seed: Optional[int] = None,
    target_url: Optional[str] = None,
    chameleon: bool = False,
):
    """Generate a new fingerprint identity."""
    identity = orchestrator.identity_manager.create_identity(
        seed=seed, target_url=target_url, chameleon=chameleon,
    )
    return identity.model_dump(mode="json")


@app.post("/api/fingerprints/batch")
async def generate_fingerprint_batch(count: int = 10):
    """Generate a batch of fingerprint identities."""
    identities = []
    for _ in range(min(count, 100)):
        identity = orchestrator.identity_manager.create_identity()
        identities.append(identity.model_dump(mode="json"))
    return {"count": len(identities), "identities": identities}


# ============================================================
# Intelligence Endpoints
# ============================================================

@app.get("/api/intelligence/memory")
async def get_memory_stats():
    """Get immune memory statistics."""
    return orchestrator.immune_memory.get_stats()


@app.get("/api/intelligence/pheromones")
async def get_pheromones():
    """Get all pheromone data."""
    return orchestrator.pheromone.get_all_pheromones()


@app.get("/api/intelligence/pheromones/{site}")
async def get_site_pheromones(site: str):
    """Get pheromone summary for a site."""
    return orchestrator.pheromone.get_site_summary(site)


@app.post("/api/intelligence/pheromones/decay")
async def trigger_pheromone_decay():
    """Trigger pheromone decay manually."""
    orchestrator.pheromone.decay_all()
    return {"status": "decayed"}


@app.get("/api/intelligence/ooda-history")
async def ooda_history():
    """Get OODA loop cycle history."""
    return {
        "cycle_count": orchestrator.ooda.cycle_count,
        "recent_cycles": [],
    }


# ============================================================
# System Endpoints
# ============================================================

@app.get("/api/health")
async def health_check():
    """Enhanced health check endpoint."""
    try:
        queue_size = len(orchestrator._job_queue) if hasattr(orchestrator, '_job_queue') else 0
    except Exception:
        queue_size = 0
    return {
        "status": "healthy",
        "version": "2.0.0",
        "uptime_seconds": time.time() - orchestrator._start_time,
        "browser_pool": orchestrator._browser_pool.browser_count if orchestrator._browser_pool else 0,
        "identities": orchestrator.identity_manager.pool_size,
        "proxies": orchestrator.proxy_pool.get_stats(),
        "schedules": len(orchestrator.scheduler.list_schedules()),
        "jobs_in_queue": queue_size,
    }


@app.get("/api/stats")
async def get_stats():
    """Get system-wide statistics."""
    stats = orchestrator.get_stats()
    return stats.model_dump(mode="json")


@app.get("/api/version")
async def version():
    """Get version information."""
    return {
        "version": "2.0.0",
        "api_version": "2.0",
        "engine": "AnythingScraper Orchestra",
        "python": True,
    }


# ============================================================
# WebSocket for Real-time Updates
# ============================================================

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                pass


ws_manager = ConnectionManager()


@app.websocket("/ws/jobs")
async def websocket_jobs(websocket: WebSocket):
    """WebSocket endpoint for real-time job updates."""
    await ws_manager.connect(websocket)
    try:
        while True:
            jobs = orchestrator.list_jobs(limit=10)
            stats = orchestrator.get_stats()
            await websocket.send_json({
                "type": "update",
                "jobs": [j.model_dump(mode="json") for j in jobs],
                "stats": stats.model_dump(mode="json"),
            })
            await asyncio.sleep(3)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


# ============================================================
# Root
# ============================================================

@app.get("/")
async def root():
    """Root endpoint with API info."""
    return {
        "name": "AnythingScraper Orchestra",
        "version": "2.0.0",
        "description": "Enterprise AI Scraping Orchestra with adaptive intelligence",
        "features": [
            "dual-browser-stealth", "ooda-loop", "immune-memory",
            "pheromone-coordination", "chameleon-camouflage",
            "job-scheduling", "api-auth", "webhooks",
            "proxy-pool", "analytics", "change-detection",
            "schema-extraction", "mcp-protocol",
        ],
        "endpoints": {
            "scrape": "/api/scrape",
            "jobs": "/api/jobs",
            "schedules": "/api/schedules",
            "profiles": "/api/profiles",
            "proxies": "/api/proxies",
            "webhooks": "/api/webhooks",
            "analytics": "/api/analytics",
            "monitors": "/api/monitors",
            "fingerprints": "/api/fingerprints",
            "intelligence": "/api/intelligence",
            "auth": "/api/auth",
            "health": "/api/health",
            "stats": "/api/stats",
            "websocket": "/ws/jobs",
        },
    }
