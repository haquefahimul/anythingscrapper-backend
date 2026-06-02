"""Configuration management for AnythingScraper Orchestra."""

import os
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field


class Settings(BaseModel):
    """Application settings loaded from environment and defaults."""

    # Storage
    storage_dir: str = Field(default_factory=lambda: os.getenv("SCRAPER_STORAGE_DIR", "/home/z/my-project/download"))
    db_path: str = Field(default_factory=lambda: os.getenv("SCRAPER_DB_PATH", "/home/z/my-project/scraper-engine/data/orchestra.db"))
    profiles_dir: str = Field(default_factory=lambda: os.getenv("SCRAPER_PROFILES_DIR", "/home/z/my-project/scraper-engine/profiles"))

    # Browser
    headless: bool = Field(default_factory=lambda: os.getenv("SCRAPER_HEADLESS", "true").lower() == "true")
    max_browsers: int = Field(default_factory=lambda: int(os.getenv("SCRAPER_MAX_BROWSERS", "5")))
    browser_timeout: int = Field(default=60000, description="Browser operation timeout in ms")

    # Proxy
    proxy_url: Optional[str] = Field(default_factory=lambda: os.getenv("PROXY_URL", None))
    proxy_url_residential: Optional[str] = Field(default_factory=lambda: os.getenv("PROXY_URL_RESIDENTIAL", None))

    # API Server
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)

    # Intelligence
    memory_decay_rate: float = Field(default=0.95, description="Confidence decay per day")
    pheromone_half_life: int = Field(default=86400, description="Pheromone evaporation in seconds")
    max_ooda_cycles: int = Field(default=5, description="Max OODA loops before giving up")

    # Export
    export_dir: str = Field(default_factory=lambda: os.getenv("SCRAPER_EXPORT_DIR", "/home/z/my-project/download"))

    # Logging
    log_level: str = Field(default_factory=lambda: os.getenv("SCRAPER_LOG_LEVEL", "INFO"))

    class Config:
        env_prefix = "SCRAPER_"


# Singleton settings instance
_settings: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        # Ensure directories exist
        Path(_settings.storage_dir).mkdir(parents=True, exist_ok=True)
        Path(_settings.export_dir).mkdir(parents=True, exist_ok=True)
        Path(_settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    return _settings
