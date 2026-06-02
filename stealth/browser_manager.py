"""Browser pool manager with FULL stealth capabilities using CloakBrowser + Camoufox.

Per the AnythingScraper MD spec:
- L4 Stealth: CloakBrowser (57 C++ patches, Chromium) / Camoufox (Juggler isolation, Firefox)
- L3 Automation: Playwright (universal API over both browsers)
- BrowserRouter: Selects optimal browser per site difficulty/anti-bot type
- Humanize: Bezier mouse curves, per-character typing, scroll deceleration
- Identity Binding: Fingerprint + Proxy + Cookies from single seed
- Residential Proxy: GeoIP auto-detect timezone/locale from proxy IP
"""

from __future__ import annotations
import asyncio
import hashlib
import time
import random
from typing import Optional, AsyncGenerator
from playwright.async_api import Browser, BrowserContext, Page

from core.models import FingerprintIdentity, ScrapingIdentity, BrowserType, AntiBotType, Difficulty
from stealth.anti_detection import get_stealth_init_scripts, get_tracking_block_rules
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


# ======================================================================
# Browser Router — Per MD Spec Part 1.3
# Selects CloakBrowser or Camoufox based on site difficulty and anti-bot type
# ======================================================================

class BrowserRouter:
    """Selects CloakBrowser or Camoufox based on site difficulty and type.
    
    Strategy per MD spec:
    - easy/medium → CloakBrowser (lightweight Chromium with 57 C++ patches)
    - hard/extreme → Camoufox (Firefox with Juggler isolation)
    - cloudflare → CloakBrowser (passes Turnstile, scores 0.9 reCAPTCHA v3)
    - recaptcha → CloakBrowser (scores 0.9 on reCAPTCHA v3)
    - akamai → Camoufox (Akamai tests for SpiderMonkey-specific behavior)
    """

    STRATEGY_MAP = {
        "easy":      "cloakbrowser",     # Lightweight Chromium is fine
        "medium":    "cloakbrowser",     # CloakBrowser's 57 patches handle most
        "hard":      "camoufox",         # Firefox with Juggler isolation
        "extreme":   "camoufox",         # Full Firefox + humanize + proxy
        "cloudflare": "cloakbrowser",    # CloakBrowser passes Turnstile
        "recaptcha":  "cloakbrowser",    # CloakBrowser scores 0.9 on reCAPTCHA v3
        "akamai":    "camoufox",         # Akamai tests for SpiderMonkey-specific behavior
    }

    @classmethod
    def select(cls, difficulty: str = "medium", anti_bot: str = "") -> str:
        """Select browser engine based on site profile.
        
        Anti-bot type takes priority over difficulty rating.
        Returns: 'cloakbrowser' or 'camoufox'
        """
        # Anti-bot type takes priority
        if anti_bot and anti_bot.lower() in cls.STRATEGY_MAP:
            return cls.STRATEGY_MAP[anti_bot.lower()]

        # Fallback to difficulty rating
        return cls.STRATEGY_MAP.get(difficulty, "cloakbrowser")

    @classmethod
    def select_from_profile(cls, profile=None, url: str = "") -> str:
        """Select browser from a SiteProfile object or URL."""
        if profile:
            difficulty = profile.difficulty.value if hasattr(profile.difficulty, 'value') else str(profile.difficulty)
            anti_bot = profile.anti_bot.value if hasattr(profile.anti_bot, 'value') else str(profile.anti_bot)
            return cls.select(difficulty=difficulty, anti_bot=anti_bot)
        return "cloakbrowser"  # Default to CloakBrowser


# ======================================================================
# StealthPage — A page with all stealth measures applied
# ======================================================================

class StealthPage:
    """A page with stealth measures already applied."""

    def __init__(self, page: Page, context: BrowserContext, browser: Browser,
                 identity: Optional[ScrapingIdentity] = None,
                 browser_engine: str = "cloakbrowser"):
        self.page = page
        self.context = context
        self.browser = browser
        self.identity = identity
        self.browser_engine = browser_engine
        self._created_at = time.time()

    @property
    def age_seconds(self) -> float:
        return time.time() - self._created_at


# ======================================================================
# BrowserPool — Full Stealth Dual-Browser Pool
# ======================================================================

class BrowserPool:
    """Pool of stealth browser instances using CloakBrowser + Camoufox.
    
    Implements the 4-Layer Dual-Browser Scraping Stack from the MD spec:
    - L4: CloakBrowser (Chromium, 57 C++ patches) / Camoufox (Firefox, Juggler)
    - L3: Playwright automation
    - Identity binding: Fingerprint + Proxy + Cookies from single seed
    - Humanize: Built-in via CloakBrowser/Camoufox humanize mode
    """

    def __init__(self, max_browsers: int = 5):
        self.settings = get_settings()
        self.max_browsers = max_browsers
        self._browsers: list[Browser] = []
        self._contexts: list[BrowserContext] = []
        self._available: asyncio.Queue[StealthPage] | None = None  # Lazy init
        self._in_use: set[StealthPage] = set()
        self._lock: asyncio.Lock | None = None  # Lazy init
        self._initialized = False
        self._camoufox_available = False
        self._camoufox_instances = []
        self._playwright_instances = []
        
        # Check if camoufox binary is available
        try:
            from camoufox.pkgman import get_path
            if get_path():
                self._camoufox_available = True
        except Exception:
            pass
        
        logger.info(f"BrowserPool created (CloakBrowser=ready, Camoufox={'ready' if self._camoufox_available else 'fallback'})")

    async def initialize(self):
        """Initialize the pool."""
        if not self._initialized:
            # Lazy-init asyncio primitives inside event loop
            self._available = asyncio.Queue()
            self._lock = asyncio.Lock()
            self._initialized = True
            logger.info("BrowserPool initialized with CloakBrowser + Camoufox stealth engines")

    async def shutdown(self):
        """Close all browsers."""
        for page in list(self._in_use):
            await self._release_page(page)
        while not self._available.empty():
            page = self._available.get_nowait()
            try:
                await page.context.close()
            except Exception:
                pass
        for browser in self._browsers:
            try:
                await browser.close()
            except Exception:
                pass
        self._browsers.clear()
        self._contexts.clear()

        # Close all Camoufox instances
        for instance in self._camoufox_instances:
            try:
                await instance.__aexit__(None, None, None)
            except Exception:
                pass
        self._camoufox_instances.clear()

        # Close all Playwright instances
        for pw in self._playwright_instances:
            try:
                await pw.stop()
            except Exception:
                pass
        self._playwright_instances.clear()

        self._initialized = False
        logger.info("BrowserPool shut down")

    async def get_page(
        self,
        identity: Optional[ScrapingIdentity] = None,
        browser_type: BrowserType = BrowserType.AUTO,
        humanize: bool = False,
        block_images: bool = False,
        headless: bool = True,
        difficulty: str = "medium",
        anti_bot: str = "",
        target_url: str = "",
        proxy_url: str = "",
    ) -> StealthPage:
        """Get a stealth page from the pool or create a new one.
        
        Uses BrowserRouter to select optimal browser engine.
        """
        await self.initialize()

        # Try to get an available page
        try:
            page = self._available.get_nowait()
            self._in_use.add(page)
            return page
        except asyncio.QueueEmpty:
            pass

        # Determine browser engine via router
        if browser_type == BrowserType.FIREFOX:
            engine = "camoufox"
        elif browser_type == BrowserType.CHROMIUM:
            engine = "cloakbrowser"
        else:
            engine = BrowserRouter.select(difficulty=difficulty, anti_bot=anti_bot)

        # Create a new stealth page
        async with self._lock:
            stealth_page = await self._create_stealth_page(
                identity=identity,
                engine=engine,
                humanize=humanize,
                block_images=block_images,
                headless=headless,
                target_url=target_url,
                proxy_url=proxy_url,
            )
            self._in_use.add(stealth_page)
            return stealth_page

    async def _create_stealth_page(
        self,
        identity: Optional[ScrapingIdentity] = None,
        engine: str = "cloakbrowser",
        humanize: bool = False,
        block_images: bool = False,
        headless: bool = True,
        target_url: str = "",
        proxy_url: str = "",
    ) -> StealthPage:
        """Create a stealth browser page using CloakBrowser or Camoufox.
        
        Per MD spec:
        - CloakBrowser: 57 C++ patches, passes Turnstile, reCAPTCHA v3 0.9
        - Camoufox: Firefox + Juggler isolation, invisible to page JS
        - Humanize: Bezier mouse curves, per-character typing, scroll deceleration
        - Identity Binding: Fingerprint + Proxy + Geolocation from single seed
        """
        fp = identity.fingerprint if identity else FingerprintIdentity()

        # === Build proxy config ===
        proxy_config = None
        if proxy_url:
            proxy_config = proxy_url
        elif identity and identity.proxy_url:
            proxy_config = identity.proxy_url

        if engine == "camoufox" and self._camoufox_available:
            return await self._create_camoufox_page(
                fp=fp, identity=identity, proxy_url=proxy_config,
                humanize=humanize, block_images=block_images, headless=headless,
            )
        else:
            # Primary: CloakBrowser (57 C++ patches, Chromium)
            return await self._create_cloakbrowser_page(
                fp=fp, identity=identity, proxy_url=proxy_config,
                humanize=humanize, block_images=block_images, headless=headless,
            )

    async def _create_cloakbrowser_page(
        self,
        fp: FingerprintIdentity,
        identity: Optional[ScrapingIdentity],
        proxy_url: Optional[str],
        humanize: bool,
        block_images: bool,
        headless: bool,
    ) -> StealthPage:
        """Launch CloakBrowser — Custom Chromium with 57 C++ patches.
        
        Per MD spec Part 3:
        - canvas noise injection, WebGL vendor/renderer spoofing
        - Audio normalization, TLS ja3n/ja4 matching real Chrome
        - navigator.webdriver=false, window.chrome=object, plugins.length=5
        - GeoIP auto-detect timezone/locale from proxy IP
        - Humanize: Bezier mouse, per-char typing, scroll decelerate
        - Per-connection fingerprint seeds
        """
        try:
            from cloakbrowser import launch_async
            
            # Build CloakBrowser args per MD spec
            launch_kwargs = {
                "headless": headless,
                "stealth_args": True,      # Include default fingerprint args
                "humanize": humanize,       # Bezier mouse curves, per-char typing
                "timezone": fp.timezone,
                "locale": fp.locale,
            }

            # Fingerprint seed binding — per MD spec Identity Binding Principle
            if fp.seed and fp.seed > 0:
                launch_kwargs["args"] = [f"--fingerprint={fp.seed}"]
            
            # Additional fingerprint flags per MD spec Part 3.7
            extra_args = launch_kwargs.get("args", [])
            extra_args.extend([
                f"--fingerprint-platform={'macos' if fp.os == 'macos' else 'windows'}",
                f"--fingerprint-gpu-vendor={fp.gpu_vendor}",
                f"--fingerprint-gpu-renderer={fp.gpu_renderer}",
                f"--fingerprint-hardware-concurrency={fp.hardware_concurrency}",
                f"--fingerprint-device-memory={fp.device_memory}",
                f"--fingerprint-screen-width={fp.screen_width}",
                f"--fingerprint-screen-height={fp.screen_height}",
            ])
            launch_kwargs["args"] = extra_args

            # Proxy configuration — per MD spec Part 3.8
            if proxy_url:
                launch_kwargs["proxy"] = proxy_url
                launch_kwargs["geoip"] = True  # Auto-detect tz/locale from proxy IP
                # WebRTC IP leak prevention
                launch_kwargs["args"].append("--fingerprint-webrtc-ip=auto")

            # Humanize config — per MD spec Part 3.6
            if humanize:
                launch_kwargs["humanize"] = True
                launch_kwargs["human_preset"] = "default"
                # Custom humanize params for more realistic behavior
                launch_kwargs["human_config"] = {
                    "typing_delay": 70,               # ms per character
                    "typing_delay_spread": 40,         # variance
                    "typing_pause_chance": 0.1,        # 10% thinking pause
                    "mistype_chance": 0.02,            # 2% typo rate with self-correction
                    "mouse_steps_divisor": 8,          # Bezier curve smoothness
                    "mouse_overshoot_chance": 0.15,    # 15% overshoot
                    "scroll_delta_base": (80, 130),    # scroll distance px
                }

            # Launch CloakBrowser
            browser = await launch_async(**launch_kwargs)
            self._browsers.append(browser)

            # Create context with viewport
            context = await browser.new_context(
                viewport={"width": fp.screen_width, "height": fp.screen_height},
                locale=fp.locale,
                timezone_id=fp.timezone,
                color_scheme="light",
                device_scale_factor=fp.device_pixel_ratio,
                java_script_enabled=True,
                ignore_https_errors=True,
            )
            self._contexts.append(context)

            # Create page
            page = await context.new_page()

            # Block tracking resources — per MD spec "Always block tracking pixels"
            tracking_rules = get_tracking_block_rules()
            async def block_tracking(route):
                await route.abort()
            for pattern in tracking_rules:
                try:
                    await page.route(pattern, block_tracking)
                except Exception:
                    pass

            # Set default timeout
            page.set_default_timeout(self.settings.browser_timeout)
            page.set_default_navigation_timeout(self.settings.browser_timeout)

            logger.info(f"CloakBrowser page created (fp_seed={fp.seed}, humanize={humanize}, proxy={'yes' if proxy_url else 'no'})")

            return StealthPage(
                page=page,
                context=context,
                browser=browser,
                identity=identity,
                browser_engine="cloakbrowser",
            )

        except ImportError:
            logger.warning("CloakBrowser not installed, falling back to stealth Playwright")
            return await self._create_playwright_fallback_page(
                fp=fp, identity=identity, proxy_url=proxy_url,
                humanize=humanize, block_images=block_images, headless=headless,
                engine="chromium",
            )
        except Exception as e:
            logger.error(f"CloakBrowser launch failed: {e}, falling back to stealth Playwright")
            return await self._create_playwright_fallback_page(
                fp=fp, identity=identity, proxy_url=proxy_url,
                humanize=humanize, block_images=block_images, headless=headless,
                engine="chromium",
            )

    async def _create_camoufox_page(
        self,
        fp: FingerprintIdentity,
        identity: Optional[ScrapingIdentity],
        proxy_url: Optional[str],
        humanize: bool,
        block_images: bool,
        headless: bool,
    ) -> StealthPage:
        """Launch Camoufox — Custom Firefox with Juggler protocol isolation.
        
        Per MD spec Part 4:
        - C++ fingerprint interception, invisible to page JS
        - Juggler protocol: Playwright JS runs in isolated scope
        - Per-context unique fingerprints
        - WebRTC IP spoofing at protocol level
        - Bundled uBlock Origin
        - Humanize: Human cursor (C++ rewrite)
        """
        try:
            from camoufox.async_api import AsyncCamoufox

            # Build Camoufox config per MD spec Part 4.3
            camoufox_kwargs = {
                "headless": headless,
                "os": fp.os if fp.os in ("windows", "macos", "linux") else "windows",
                "humanize": True if humanize else None,  # Camoufox humanize is a float (max cursor time in seconds)
                "block_webrtc": True,       # Prevent WebRTC leaks
                "disable_coop": True,       # Cloudflare Turnstile support
                "enable_cache": False,      # Low memory
                "fingerprint_preset": True, # Use real fingerprint presets
            }

            if block_images:
                camoufox_kwargs["block_images"] = True

            # Proxy configuration — per MD spec Part 4.3
            if proxy_url:
                try:
                    from urllib.parse import urlparse
                    parsed = urlparse(proxy_url)
                    camoufox_kwargs["proxy"] = {
                        "server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port or 80}",
                    }
                    if parsed.username:
                        camoufox_kwargs["proxy"]["username"] = parsed.username
                    if parsed.password:
                        camoufox_kwargs["proxy"]["password"] = parsed.password
                    camoufox_kwargs["geoip"] = True  # Auto-match proxy location
                except Exception:
                    camoufox_kwargs["proxy"] = {"server": proxy_url}
                    camoufox_kwargs["geoip"] = True

            # Locale
            if fp.locale:
                camoufox_kwargs["locale"] = fp.locale

            # Launch Camoufox (without context manager so browser stays alive)
            camoufox_instance = AsyncCamoufox(**camoufox_kwargs)
            browser = await camoufox_instance.__aenter__()
            self._camoufox_instances.append(camoufox_instance)
            self._browsers.append(browser)

            page = await browser.new_page()

            # Block tracking resources
            tracking_rules = get_tracking_block_rules()
            async def block_tracking(route):
                await route.abort()
            for pattern in tracking_rules:
                try:
                    await page.route(pattern, block_tracking)
                except Exception:
                    pass

            # Set default timeout
            page.set_default_timeout(self.settings.browser_timeout)
            page.set_default_navigation_timeout(self.settings.browser_timeout)

            logger.info(f"Camoufox page created (os={fp.os}, humanize={humanize}, proxy={'yes' if proxy_url else 'no'})")

            context = page.context

            return StealthPage(
                page=page,
                context=context,
                browser=browser,
                identity=identity,
                browser_engine="camoufox",
            )

        except ImportError:
            logger.warning("Camoufox not installed, falling back to stealth Playwright Firefox")
            return await self._create_playwright_fallback_page(
                fp=fp, identity=identity, proxy_url=proxy_url,
                humanize=humanize, block_images=block_images, headless=headless,
                engine="firefox",
            )
        except Exception as e:
            logger.error(f"Camoufox launch failed: {e}, falling back to stealth Playwright")
            return await self._create_playwright_fallback_page(
                fp=fp, identity=identity, proxy_url=proxy_url,
                humanize=humanize, block_images=block_images, headless=headless,
                engine="firefox",
            )

    async def _create_playwright_fallback_page(
        self,
        fp: FingerprintIdentity,
        identity: Optional[ScrapingIdentity],
        proxy_url: Optional[str],
        humanize: bool,
        block_images: bool,
        headless: bool,
        engine: str = "chromium",
    ) -> StealthPage:
        """Fallback: Launch stealth Playwright when CloakBrowser/Camoufox binaries unavailable.
        
        Applies JS-based anti-detection as a secondary defense layer.
        This is NOT as good as the C++ level patches but better than raw Playwright.
        """
        from playwright.async_api import async_playwright
        
        pw = await async_playwright().start()
        self._playwright_instances.append(pw)

        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-features=IsolateOrigins,site-per-process",
            "--disable-infobars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-ipc-flooding-protection",
            f"--window-size={fp.screen_width},{fp.screen_height}",
        ]

        if block_images:
            launch_args.append("--blink-settings=imagesEnabled=false")

        # Launch with fallback
        if engine == "firefox":
            try:
                browser = await pw.firefox.launch(headless=headless)
            except Exception:
                browser = await pw.chromium.launch(headless=headless, args=launch_args)
                engine = "chromium"
        else:
            browser = await pw.chromium.launch(headless=headless, args=launch_args)

        self._browsers.append(browser)

        # Build context options with stealth
        context_options = {
            "viewport": {"width": fp.screen_width, "height": fp.screen_height},
            "user_agent": fp.user_agent,
            "locale": fp.locale,
            "timezone_id": fp.timezone,
            "color_scheme": "light",
            "device_scale_factor": fp.device_pixel_ratio,
            "java_script_enabled": True,
            "ignore_https_errors": True,
            "extra_http_headers": {
                "Accept-Language": f"{fp.locale},en;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Encoding": "gzip, deflate, br",
                "Sec-Ch-Ua": '"Chromium";v="125", "Google Chrome";v="125", "Not-A.Brand";v="99"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": f'"{fp.os.capitalize()}"',
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Upgrade-Insecure-Requests": "1",
            },
        }

        # Proxy
        if proxy_url:
            try:
                from urllib.parse import urlparse
                parsed = urlparse(proxy_url)
                context_options["proxy"] = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port or 80}"}
                if parsed.username:
                    context_options["proxy"]["username"] = parsed.username
                    context_options["proxy"]["password"] = parsed.password
            except Exception:
                context_options["proxy"] = {"server": proxy_url}
        elif identity and identity.proxy_server:
            context_options["proxy"] = {"server": identity.proxy_server}
            if identity.proxy_username:
                context_options["proxy"]["username"] = identity.proxy_username
                context_options["proxy"]["password"] = identity.proxy_password

        context = await browser.new_context(**context_options)
        self._contexts.append(context)

        # Create page
        page = await context.new_page()

        # Apply stealth init scripts (JS-level, secondary to C++ patches)
        for script in get_stealth_init_scripts():
            try:
                await page.add_init_script(script)
            except Exception as e:
                logger.debug(f"Failed to add init script: {e}")

        # Block tracking resources
        tracking_rules = get_tracking_block_rules()
        async def block_tracking(route):
            await route.abort()
        for pattern in tracking_rules:
            try:
                await page.route(pattern, block_tracking)
            except Exception:
                pass

        page.set_default_timeout(self.settings.browser_timeout)
        page.set_default_navigation_timeout(self.settings.browser_timeout)

        logger.info(f"Stealth Playwright fallback page created (engine={engine}, humanize={humanize})")

        return StealthPage(
            page=page,
            context=context,
            browser=browser,
            identity=identity,
            browser_engine=f"playwright_{engine}_fallback",
        )

    async def release_page(self, stealth_page: StealthPage):
        """Release a page back to the pool for reuse.
        
        Instead of closing the browser, we close only the page and return
        the context+browser to the available queue. New pages can be created
        on the same context, preserving the fingerprint and proxy binding.
        """
        if stealth_page in self._in_use:
            self._in_use.discard(stealth_page)

        try:
            # Close only the page, not the browser/context — allows reuse
            await stealth_page.page.close()
        except Exception as e:
            logger.debug(f"Error closing page: {e}")

        # Return to available pool if pool not full
        if self._available and len(self._in_use) + self._available.qsize() < self.max_browsers * 2:
            try:
                self._available.put_nowait(stealth_page)
                logger.debug(f"Page returned to pool (in_use={len(self._in_use)}, available={self._available.qsize()})")
                return
            except Exception:
                pass

        # Pool full or queue issue — close the context and browser
        try:
            await stealth_page.context.close()
            if stealth_page.browser in self._browsers:
                self._browsers.remove(stealth_page.browser)
            await stealth_page.browser.close()
        except Exception as e:
            logger.debug(f"Error closing browser during pool overflow: {e}")

    async def _release_page(self, stealth_page: StealthPage):
        """Internal release."""
        await self.release_page(stealth_page)

    @property
    def active_count(self) -> int:
        return len(self._in_use)

    @property
    def browser_count(self) -> int:
        return len(self._browsers)
