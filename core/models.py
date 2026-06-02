"""Core Pydantic models for AnythingScraper Orchestra - Enterprise SaaS Grade."""

from __future__ import annotations
import enum
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


# ============================================================
# Enums
# ============================================================

class BrowserType(str, enum.Enum):
    CHROMIUM = "chromium"
    FIREFOX = "firefox"
    AUTO = "auto"


class OutputFormat(str, enum.Enum):
    HTML = "html"
    MARKDOWN = "markdown"
    TEXT = "text"
    JSON = "json"
    PDF = "pdf"
    CSV = "csv"


class JobState(str, enum.Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    RETRYING = "retrying"


class AntiBotType(str, enum.Enum):
    NONE = "none"
    CLOUDFLARE = "cloudflare"
    RECAPTCHA = "recaptcha"
    AKAMAI = "akamai"
    DATADOME = "datadome"
    PERIMETERX = "perimeterx"
    KASADA = "kasada"
    IMPERVA = "imperva"
    SHAPE_SECURITY = "shape_security"
    F5_BIG_IP = "f5_big_ip"
    GENERIC = "generic"


class Difficulty(str, enum.Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXTREME = "extreme"


class ProxyTier(str, enum.Enum):
    DATACENTER = "datacenter"
    RESIDENTIAL = "residential"
    MOBILE = "mobile"
    ISP = "isp"


class JobPriority(str, enum.Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class ScheduleState(str, enum.Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    DISABLED = "disabled"
    ERROR = "error"


class WebhookEvent(str, enum.Enum):
    JOB_STARTED = "job.started"
    JOB_COMPLETED = "job.completed"
    JOB_FAILED = "job.failed"
    SCHEDULE_TRIGGERED = "schedule.triggered"
    SITE_CHANGED = "site.changed"
    PROXY_DOWN = "proxy.down"
    IDENTITY_BURNED = "identity.burned"


class AnalyticsEventType(str, enum.Enum):
    SCRAPE_SUCCESS = "scrape.success"
    SCRAPE_FAILURE = "scrape.failure"
    BLOCK_DETECTED = "block.detected"
    PROXY_FAILURE = "proxy.failure"
    IDENTITY_BURNED = "identity.burned"
    CAPTCHA_ENCOUNTERED = "captcha.encountered"
    STRATEGY_APPLIED = "strategy.applied"
    CHANGE_DETECTED = "change.detected"


class PermissionLevel(str, enum.Enum):
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


# ============================================================
# Core Domain Models
# ============================================================

class FingerprintIdentity(BaseModel):
    """A complete browser fingerprint identity, derived from a seed."""
    seed: int = Field(default=0, description="Master seed for deterministic generation")
    os: str = Field(default="windows", description="Operating system to spoof")
    platform: str = Field(default="Win32", description="navigator.platform value")
    screen_width: int = Field(default=1920)
    screen_height: int = Field(default=1080)
    device_pixel_ratio: float = Field(default=1.0)
    gpu_vendor: str = Field(default="NVIDIA Corporation")
    gpu_renderer: str = Field(default="GeForce GTX 1060")
    hardware_concurrency: int = Field(default=8)
    device_memory: int = Field(default=8)
    timezone: str = Field(default="America/New_York")
    locale: str = Field(default="en-US")
    user_agent: str = Field(default="")
    webrtc_ip: str = Field(default="", description="WebRTC IP to spoof, auto from proxy")
    color_depth: int = Field(default=24)
    model_config = {"arbitrary_types_allowed": True}


class ScrapingIdentity(BaseModel):
    """Triple: Fingerprint + Proxy + Cookies - all derived consistently."""
    id: str = Field(default="", description="Unique identity ID")
    fingerprint: FingerprintIdentity = Field(default_factory=FingerprintIdentity)
    proxy_url: str = Field(default="", description="Proxy URL bound to this identity")
    proxy_server: str = Field(default="", description="Proxy server address")
    proxy_username: str = Field(default="")
    proxy_password: str = Field(default="")
    cookies: list[dict] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_used: datetime = Field(default_factory=datetime.utcnow)
    success_count: int = Field(default=0)
    block_count: int = Field(default=0)


class SiteProfile(BaseModel):
    """YAML-driven site configuration."""
    name: str
    domain: str
    difficulty: Difficulty = Difficulty.MEDIUM
    anti_bot: AntiBotType = AntiBotType.NONE
    browser_preference: BrowserType = BrowserType.AUTO
    humanize: bool = False
    block_images: bool = False
    block_webrtc: bool = True
    selectors: dict[str, str] = Field(default_factory=dict)
    wait_for: str = Field(default="body", description="CSS selector to wait for")
    wait_timeout: int = Field(default=30000, description="Max wait in ms")
    extra_headers: dict[str, str] = Field(default_factory=dict)
    request_delay: tuple[float, float] = Field(default=(1.0, 5.0), description="Min/max delay between requests")
    pages_per_session: int = Field(default=5, description="Pages before identity change")
    description: str = Field(default="")
    tags: list[str] = Field(default_factory=list)


class ScrapeRequest(BaseModel):
    """Incoming scrape job request - Enterprise grade."""
    url: str
    output_formats: list[OutputFormat] = Field(default_factory=lambda: [OutputFormat.HTML, OutputFormat.MARKDOWN])
    site_profile: Optional[str] = Field(default=None, description="Profile name or auto-detect")
    browser_type: BrowserType = BrowserType.AUTO
    humanize: Optional[bool] = None
    proxy_url: Optional[str] = None
    proxy_tier: ProxyTier = ProxyTier.DATACENTER
    selectors: dict[str, str] = Field(default_factory=dict)
    wait_for: Optional[str] = None
    wait_timeout: int = 30000
    block_images: bool = False
    javascript: Optional[str] = Field(default=None, description="Custom JS to execute after page load")
    javascript_enabled: bool = True
    follow_links: bool = False
    follow_pagination: bool = False
    max_pages: int = 1
    depth: int = 0
    max_retries: int = 3
    retry_delay: float = 5.0
    schedule_id: Optional[str] = None
    webhook_url: Optional[str] = None
    cookies: list[dict] = Field(default_factory=list)
    headers: dict[str, str] = Field(default_factory=dict)
    priority: JobPriority = JobPriority.NORMAL
    tags: list[str] = Field(default_factory=list)


class CaptureResult(BaseModel):
    """Unified output from all capture sources."""
    url: str
    html_source: str = ""
    markdown_content: str = ""
    text_content: str = ""
    title: str = ""
    description: str = ""
    og_tags: dict[str, str] = Field(default_factory=dict)
    api_responses: list[dict] = Field(default_factory=list)
    console_messages: list[dict] = Field(default_factory=list)
    js_errors: list[str] = Field(default_factory=list)
    css_extractions: dict[str, Any] = Field(default_factory=dict)
    screenshots: list[str] = Field(default_factory=list, description="Base64 encoded screenshots")
    cookies: list[dict] = Field(default_factory=list)
    network_log: list[dict] = Field(default_factory=list)
    structured_data: list[dict] = Field(default_factory=list, description="JSON-LD, microdata, etc.")
    metadata: dict[str, Any] = Field(default_factory=dict)
    timing_ms: float = 0.0


class ScrapeResult(BaseModel):
    """Final result of a scrape job - Enterprise grade."""
    job_id: str
    url: str
    status: str = "completed"
    capture: CaptureResult = Field(default_factory=lambda: CaptureResult(url=""))
    exports: dict[str, str] = Field(default_factory=dict, description="Format -> file path")
    error: Optional[str] = None
    attempts: int = 1
    identity_used: Optional[str] = None
    browser_used: str = ""
    anti_bot_detected: str = ""
    evasion_strategy: str = ""
    proxy_used: str = ""
    proxy_country: str = ""
    schedule_id: Optional[str] = None
    detected_schema: Optional[dict] = None
    change_detected: bool = False
    quality_score: float = 0.0
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    total_time_ms: float = 0.0


class JobStatus(BaseModel):
    """Job tracking model - Enterprise grade."""
    id: str
    url: str
    status: JobState = JobState.PENDING
    progress: float = 0.0
    result: Optional[ScrapeResult] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error: Optional[str] = None
    request: Optional[ScrapeRequest] = None
    retry_count: int = 0
    scheduled_job: bool = False
    priority: JobPriority = JobPriority.NORMAL
    tags: list[str] = Field(default_factory=list)


# ============================================================
# OODA Loop Models
# ============================================================

class Observation(BaseModel):
    """OODA Loop - Observation phase output."""
    url: str
    status_code: int = 0
    headers: dict[str, str] = Field(default_factory=dict)
    body_patterns: list[str] = Field(default_factory=list)
    response_time_ms: float = 0.0
    tls_version: str = ""
    javascript_errors: list[str] = Field(default_factory=list)
    challenge_detected: bool = False
    challenge_type: str = ""


class Orientation(BaseModel):
    """OODA Loop - Orientation phase output."""
    threat_level: str = "low"
    anti_bot_system: str = ""
    detection_vector: str = ""
    historical_context: str = ""
    available_countermeasures: list[str] = Field(default_factory=list)


class Decision(BaseModel):
    """OODA Loop - Decision phase output."""
    action: str = ""
    rationale: str = ""
    fallback: str = ""
    strategy_id: str = ""


class EvasionStrategy(BaseModel):
    """A specific evasion strategy with parameters."""
    id: str = ""
    name: str = ""
    browser_type: BrowserType = BrowserType.AUTO
    humanize: bool = False
    humanize_config: dict[str, Any] = Field(default_factory=dict)
    proxy_tier: str = "datacenter"
    fingerprint_seed: Optional[int] = None
    timing_jitter: tuple[float, float] = (1.0, 5.0)
    block_images: bool = False
    block_webrtc: bool = True
    extra_headers: dict[str, str] = Field(default_factory=dict)
    init_scripts: list[str] = Field(default_factory=list)
    success_count: int = 0
    fail_count: int = 0
    confidence: float = 0.5


# ============================================================
# Enterprise SaaS Models
# ============================================================

class APIKey(BaseModel):
    """API key for authentication and rate limiting."""
    id: str = Field(default="", description="Unique key ID")
    name: str = Field(default="", description="Human-readable key name")
    key_prefix: str = Field(default="", description="First 8 chars of key for display")
    key_hash: str = Field(default="", description="SHA256 hash of the full key")
    rate_limit: int = Field(default=60, description="Requests per minute")
    permission: PermissionLevel = PermissionLevel.READ
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_used: Optional[datetime] = None
    request_count: int = 0


class WebhookConfig(BaseModel):
    """Webhook configuration for event notifications."""
    id: str = Field(default="", description="Unique webhook ID")
    name: str = Field(default="", description="Human-readable webhook name")
    url: str = Field(default="", description="Webhook endpoint URL")
    events: list[WebhookEvent] = Field(default_factory=list)
    secret: str = Field(default="", description="HMAC signing secret")
    is_active: bool = True
    last_triggered: Optional[datetime] = None
    success_count: int = 0
    fail_count: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ScheduleConfig(BaseModel):
    """Cron-based job schedule."""
    id: str = Field(default="", description="Unique schedule ID")
    name: str = Field(default="", description="Human-readable schedule name")
    cron_expression: str = Field(default="0 * * * *", description="Cron expression")
    scrape_request: ScrapeRequest = Field(default_factory=lambda: ScrapeRequest(url=""))
    state: ScheduleState = ScheduleState.ACTIVE
    last_run: Optional[datetime] = None
    next_run: Optional[datetime] = None
    run_count: int = 0
    fail_count: int = 0
    last_job_id: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    timezone: str = "UTC"


class ProxyConfig(BaseModel):
    """Proxy pool entry with health tracking."""
    id: str = Field(default="", description="Unique proxy ID")
    url: str = Field(default="", description="Proxy URL")
    proxy_type: ProxyTier = ProxyTier.DATACENTER
    country: str = Field(default="", description="ISO country code")
    provider: str = Field(default="", description="Proxy provider name")
    is_healthy: bool = True
    last_check: Optional[datetime] = None
    success_rate: float = 1.0
    avg_latency_ms: float = 0.0
    total_requests: int = 0
    consecutive_failures: int = 0
    last_used: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AnalyticsEvent(BaseModel):
    """Analytics event for tracking system performance."""
    id: str = Field(default="", description="Unique event ID")
    event_type: AnalyticsEventType = AnalyticsEventType.SCRAPE_SUCCESS
    site: str = ""
    anti_bot_type: str = ""
    browser_type: str = ""
    duration_ms: float = 0.0
    success: bool = True
    strategy_id: str = ""
    proxy_type: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChangeDetection(BaseModel):
    """Site change detection monitor."""
    id: str = Field(default="", description="Unique monitor ID")
    url: str = ""
    name: str = ""
    content_hash: str = ""
    last_hash: str = ""
    change_detected: bool = False
    last_checked: Optional[datetime] = None
    check_interval_minutes: int = 60
    is_active: bool = True
    change_count: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DataSchema(BaseModel):
    """Auto-detected data schema from scraped pages."""
    id: str = Field(default="", description="Unique schema ID")
    url: str = ""
    schema_type: str = Field(default="auto", description="json-ld/microdata/rdfa/open-graph/custom")
    schema_data: dict[str, Any] = Field(default_factory=dict)
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    last_updated: datetime = Field(default_factory=datetime.utcnow)


# ============================================================
# System Models
# ============================================================

class SystemStats(BaseModel):
    """System-wide statistics - Enterprise grade."""
    total_jobs: int = 0
    completed_jobs: int = 0
    failed_jobs: int = 0
    success_rate: float = 0.0
    avg_time_ms: float = 0.0
    active_browsers: int = 0
    memory_strategies: int = 0
    identities_pool_size: int = 0
    # Enterprise additions
    avg_success_rate_by_site: dict[str, float] = Field(default_factory=dict)
    proxy_health: dict[str, Any] = Field(default_factory=dict)
    active_schedules: int = 0
    webhook_deliveries_24h: int = 0
    uptime_seconds: float = 0.0
    version: str = "2.0.0"
    total_data_scraped_mb: float = 0.0
    jobs_last_24h: int = 0
    jobs_last_7d: int = 0
    anti_bot_encounters: dict[str, int] = Field(default_factory=dict)
    browser_engine_stats: dict[str, dict] = Field(default_factory=dict)


class PaginatedResponse(BaseModel):
    """Paginated API response wrapper."""
    items: list[Any] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 0


class ErrorResponse(BaseModel):
    """Consistent error response."""
    error: str
    detail: str = ""
    code: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
