"""Site profile management - load, create, auto-detect profiles."""

from __future__ import annotations
import yaml
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from core.models import SiteProfile, BrowserType, Difficulty, AntiBotType
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class ProfileManager:
    """Manage YAML-based site profiles."""

    def __init__(self):
        self.settings = get_settings()
        self.profiles_dir = Path(self.settings.profiles_dir)
        self.profiles: dict[str, SiteProfile] = {}
        self._load_all()

    def _load_all(self):
        """Load all YAML profiles from the profiles directory."""
        if not self.profiles_dir.exists():
            self.profiles_dir.mkdir(parents=True, exist_ok=True)
            return

        for yaml_file in self.profiles_dir.glob("*.yaml"):
            try:
                self._load_profile(yaml_file)
            except Exception as e:
                logger.warning(f"Failed to load profile {yaml_file}: {e}")

        for yml_file in self.profiles_dir.glob("*.yml"):
            try:
                self._load_profile(yml_file)
            except Exception as e:
                logger.warning(f"Failed to load profile {yml_file}: {e}")

    def _load_profile(self, filepath: Path):
        """Load a single YAML profile."""
        with open(filepath, "r") as f:
            data = yaml.safe_load(f)

        if not data or "name" not in data:
            return

        # Parse enums
        difficulty = Difficulty(data.get("difficulty", "medium"))
        anti_bot = AntiBotType(data.get("anti_bot", "none"))
        browser_pref = BrowserType(data.get("browser_preference", "auto"))

        # Parse request_delay tuple
        delay = data.get("request_delay", [1.0, 5.0])
        if isinstance(delay, list) and len(delay) == 2:
            delay = tuple(delay)
        else:
            delay = (1.0, 5.0)

        profile = SiteProfile(
            name=data["name"],
            domain=data.get("domain", ""),
            difficulty=difficulty,
            anti_bot=anti_bot,
            browser_preference=browser_pref,
            humanize=data.get("humanize", False),
            block_images=data.get("block_images", False),
            block_webrtc=data.get("block_webrtc", True),
            selectors=data.get("selectors", {}),
            wait_for=data.get("wait_for", "body"),
            wait_timeout=data.get("wait_timeout", 30000),
            extra_headers=data.get("extra_headers", {}),
            request_delay=delay,
            pages_per_session=data.get("pages_per_session", 5),
            description=data.get("description", ""),
            tags=data.get("tags", []),
        )

        self.profiles[profile.name] = profile
        logger.debug(f"Loaded profile: {profile.name} ({profile.domain})")

    def get_profile(self, name: str) -> Optional[SiteProfile]:
        """Get a profile by name."""
        return self.profiles.get(name)

    def detect_profile(self, url: str) -> Optional[SiteProfile]:
        """Auto-detect the site profile from a URL."""
        domain = urlparse(url).netloc.replace("www.", "").lower()

        # Try exact domain match
        for profile in self.profiles.values():
            if profile.domain.lower() == domain:
                return profile

        # Try suffix match — domain ends with profile domain (e.g., "www.linkedin.com" matches "linkedin.com")
        for profile in self.profiles.values():
            prof_domain = profile.domain.lower()
            if domain == prof_domain:
                return profile
            # Match "linkedin.com" against "www.linkedin.com" or "de.linkedin.com"
            if domain.endswith('.' + prof_domain) or prof_domain.endswith('.' + domain):
                return profile

        return None

    def create_profile(self, profile: SiteProfile) -> SiteProfile:
        """Create and save a new site profile."""
        self.profiles[profile.name] = profile

        # Save to YAML
        filepath = self.profiles_dir / f"{profile.name}.yaml"
        data = {
            "name": profile.name,
            "domain": profile.domain,
            "difficulty": profile.difficulty.value,
            "anti_bot": profile.anti_bot.value,
            "browser_preference": profile.browser_preference.value,
            "humanize": profile.humanize,
            "block_images": profile.block_images,
            "block_webrtc": profile.block_webrtc,
            "selectors": profile.selectors,
            "wait_for": profile.wait_for,
            "wait_timeout": profile.wait_timeout,
            "extra_headers": profile.extra_headers,
            "request_delay": list(profile.request_delay),
            "pages_per_session": profile.pages_per_session,
            "description": profile.description,
            "tags": profile.tags,
        }

        with open(filepath, "w") as f:
            yaml.dump(data, f, default_flow_style=False)

        logger.info(f"Created profile: {profile.name}")
        return profile

    def list_profiles(self) -> list[SiteProfile]:
        """List all available profiles."""
        return list(self.profiles.values())

    def select_browser(self, profile: Optional[SiteProfile]) -> BrowserType:
        """Browser routing engine - select Chromium or Firefox based on site profile."""
        if not profile:
            return BrowserType.CHROMIUM

        # Anti-bot type takes priority
        STRATEGY_MAP = {
            AntiBotType.CLOUDFLARE: BrowserType.CHROMIUM,
            AntiBotType.RECAPTCHA: BrowserType.CHROMIUM,
            AntiBotType.AKAMAI: BrowserType.FIREFOX,
            AntiBotType.DATADOME: BrowserType.CHROMIUM,
            AntiBotType.PERIMETERX: BrowserType.CHROMIUM,
            AntiBotType.KASADA: BrowserType.FIREFOX,
            AntiBotType.GENERIC: BrowserType.CHROMIUM,
            AntiBotType.NONE: BrowserType.CHROMIUM,
        }

        if profile.browser_preference != BrowserType.AUTO:
            return profile.browser_preference

        if profile.anti_bot in STRATEGY_MAP:
            return STRATEGY_MAP[profile.anti_bot]

        # Fallback to difficulty rating
        DIFFICULTY_MAP = {
            Difficulty.EASY: BrowserType.CHROMIUM,
            Difficulty.MEDIUM: BrowserType.CHROMIUM,
            Difficulty.HARD: BrowserType.CHROMIUM,
            Difficulty.EXTREME: BrowserType.FIREFOX,
        }
        return DIFFICULTY_MAP.get(profile.difficulty, BrowserType.CHROMIUM)
