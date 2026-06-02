"""Fingerprint identity generator using V(D)J recombination-inspired approach."""

from __future__ import annotations
import hashlib
import random
from typing import Optional
from core.models import FingerprintIdentity


# V(D)J Segments for fingerprint generation
SCREEN_SEGMENTS = [
    {"width": 1920, "height": 1080, "dpr": 1.0},
    {"width": 1440, "height": 900, "dpr": 2.0},
    {"width": 2560, "height": 1440, "dpr": 1.0},
    {"width": 1366, "height": 768, "dpr": 1.0},
    {"width": 1536, "height": 864, "dpr": 1.25},
    {"width": 1280, "height": 720, "dpr": 1.0},
    {"width": 1680, "height": 1050, "dpr": 1.0},
]

GPU_SEGMENTS = [
    ("NVIDIA Corporation", "GeForce GTX 1060"),
    ("Intel Inc.", "Intel Iris Pro"),
    ("NVIDIA Corporation", "GeForce RTX 3070"),
    ("AMD", "Radeon RX 580"),
    ("Intel Inc.", "Intel UHD Graphics 630"),
    ("NVIDIA Corporation", "GeForce GTX 1650"),
    ("AMD", "Radeon RX 5700 XT"),
    ("Intel Inc.", "Intel HD Graphics 620"),
]

OS_SEGMENTS = [
    {
        "os": "windows",
        "platform": "Win32",
        "user_agent_prefix": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    },
    {
        "os": "macos",
        "platform": "MacIntel",
        "user_agent_prefix": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    },
    {
        "os": "linux",
        "platform": "Linux x86_64",
        "user_agent_prefix": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    },
]

HARDWARE_SEGMENTS = {
    "concurrency": [2, 4, 8, 12, 16],
    "memory": [2, 4, 8, 16],
}

TIMEZONE_LOCALE_MAP = {
    "US": ("America/New_York", "en-US"),
    "UK": ("Europe/London", "en-GB"),
    "DE": ("Europe/Berlin", "de-DE"),
    "FR": ("Europe/Paris", "fr-FR"),
    "JP": ("Asia/Tokyo", "ja-JP"),
    "IN": ("Asia/Kolkata", "en-IN"),
    "BR": ("America/Sao_Paulo", "pt-BR"),
    "AU": ("Australia/Sydney", "en-AU"),
}

# Chameleon camouflage: site demographics
SITE_DEMOGRAPHICS = {
    "linkedin.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "facebook.com": {
        "expected_os": ["windows", "macos", "linux"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "youtube.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "instagram.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "twitter.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "amazon.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "github.com": {
        "expected_os": ["windows", "macos", "linux"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
    "reddit.com": {
        "expected_os": ["windows", "macos"],
        "expected_screen": "desktop",
        "expected_locale_region": "US",
    },
}


class FingerprintGenerator:
    """V(D)J recombination-inspired fingerprint identity generator."""

    @staticmethod
    def generate(seed: Optional[int] = None) -> FingerprintIdentity:
        """Generate a unique fingerprint identity from seed or random."""
        rng = random.Random(seed) if seed else random.Random()
        actual_seed = seed or rng.randint(10000, 99999)

        # V(D)J recombination: combine segments
        screen = rng.choice(SCREEN_SEGMENTS)
        gpu = rng.choice(GPU_SEGMENTS)
        os_config = rng.choice(OS_SEGMENTS)
        concurrency = rng.choice(HARDWARE_SEGMENTS["concurrency"])
        memory = rng.choice(HARDWARE_SEGMENTS["memory"])

        # Derive timezone/locale from a region pick
        region = rng.choice(list(TIMEZONE_LOCALE_MAP.keys()))
        timezone, locale = TIMEZONE_LOCALE_MAP[region]

        return FingerprintIdentity(
            seed=actual_seed,
            os=os_config["os"],
            platform=os_config["platform"],
            screen_width=screen["width"],
            screen_height=screen["height"],
            device_pixel_ratio=screen["dpr"],
            gpu_vendor=gpu[0],
            gpu_renderer=gpu[1],
            hardware_concurrency=concurrency,
            device_memory=memory,
            timezone=timezone,
            locale=locale,
            user_agent=os_config["user_agent_prefix"],
            color_depth=rng.choice([24, 32]),
        )

    @staticmethod
    def generate_from_proxy(proxy_url: str) -> FingerprintIdentity:
        """Derive a consistent fingerprint from proxy URL."""
        seed = int(hashlib.sha256(proxy_url.encode()).hexdigest()[:8], 16) % 90000 + 10000
        return FingerprintGenerator.generate(seed=seed)

    @staticmethod
    def generate_chameleon(target_url: str) -> FingerprintIdentity:
        """Generate a fingerprint that matches the target site's expected demographics."""
        from urllib.parse import urlparse
        domain = urlparse(target_url).netloc.replace("www.", "")

        # Find matching demographic
        demographic = None
        for site_domain, demo in SITE_DEMOGRAPHICS.items():
            if site_domain in domain:
                demographic = demo
                break

        if demographic is None:
            # Infer: generic desktop US user
            demographic = {
                "expected_os": ["windows", "macos"],
                "expected_screen": "desktop",
                "expected_locale_region": "US",
            }

        rng = random.Random()
        actual_seed = rng.randint(10000, 99999)

        # Filter segments to match demographic
        os_choices = [s for s in OS_SEGMENTS if s["os"] in demographic["expected_os"]]
        if not os_choices:
            os_choices = OS_SEGMENTS
        os_config = rng.choice(os_choices)

        if demographic.get("expected_screen") == "desktop":
            screen = rng.choice(SCREEN_SEGMENTS[:5])  # Larger screens
        else:
            screen = rng.choice(SCREEN_SEGMENTS)

        gpu = rng.choice(GPU_SEGMENTS)
        region = demographic.get("expected_locale_region", "US")
        timezone, locale = TIMEZONE_LOCALE_MAP.get(region, ("America/New_York", "en-US"))

        return FingerprintIdentity(
            seed=actual_seed,
            os=os_config["os"],
            platform=os_config["platform"],
            screen_width=screen["width"],
            screen_height=screen["height"],
            device_pixel_ratio=screen["dpr"],
            gpu_vendor=gpu[0],
            gpu_renderer=gpu[1],
            hardware_concurrency=rng.choice(HARDWARE_SEGMENTS["concurrency"]),
            device_memory=rng.choice(HARDWARE_SEGMENTS["memory"]),
            timezone=timezone,
            locale=locale,
            user_agent=os_config["user_agent_prefix"],
            color_depth=24,
        )
