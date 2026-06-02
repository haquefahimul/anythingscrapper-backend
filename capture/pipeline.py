"""Data capture pipeline - unified capture from multiple sources."""

from __future__ import annotations
import time
import base64
import logging
from typing import Optional
from playwright.async_api import Page, Response

from core.models import CaptureResult

logger = logging.getLogger(__name__)


class CapturePipeline:
    """Unified data capture from browser page interactions."""

    def __init__(self):
        self._api_responses: list[dict] = []
        self._console_messages: list[dict] = []
        self._js_errors: list[str] = []
        self._network_log: list[dict] = []
        self._capture_api: bool = True
        self._capture_console: bool = True
        self._capture_network: bool = True

    def reset(self):
        """Reset all captured data."""
        self._api_responses.clear()
        self._console_messages.clear()
        self._js_errors.clear()
        self._network_log.clear()

    async def attach(self, page: Page, capture_api: bool = True,
                     capture_console: bool = True, capture_network: bool = True):
        """Attach capture listeners to a page."""
        self.reset()
        self._capture_api = capture_api
        self._capture_console = capture_console
        self._capture_network = capture_network

        if capture_api:
            page.on("response", self._on_response)

        if capture_console:
            page.on("console", self._on_console)
            page.on("pageerror", self._on_page_error)

        if capture_network:
            page.on("request", self._on_request)

    async def detach(self, page: Page):
        """Remove capture listeners (best effort)."""
        try:
            page.remove_listener("response", self._on_response)
            page.remove_listener("console", self._on_console)
            page.remove_listener("pageerror", self._on_page_error)
            page.remove_listener("request", self._on_request)
        except Exception:
            pass

    def _on_response(self, response: Response):
        """Capture API responses."""
        try:
            url = response.url
            content_type = response.headers.get("content-type", "")
            status = response.status

            entry = {
                "url": url,
                "status": status,
                "content_type": content_type,
                "headers": dict(response.headers),
                "timestamp": time.time(),
            }

            # Capture JSON API responses
            if self._capture_api and "json" in content_type:
                try:
                    entry["body_preview"] = ""  # Body requires async, capture later
                except Exception:
                    pass

            self._api_responses.append(entry)
            self._network_log.append({
                "type": "response",
                **entry,
            })

        except Exception as e:
            logger.debug(f"Error capturing response: {e}")

    def _on_console(self, msg):
        """Capture console messages."""
        try:
            entry = {
                "type": msg.type,
                "text": msg.text,
                "timestamp": time.time(),
            }
            self._console_messages.append(entry)
        except Exception as e:
            logger.debug(f"Error capturing console: {e}")

    def _on_page_error(self, error):
        """Capture JS errors."""
        try:
            self._js_errors.append(str(error))
        except Exception as e:
            logger.debug(f"Error capturing page error: {e}")

    def _on_request(self, request):
        """Capture network requests."""
        try:
            self._network_log.append({
                "type": "request",
                "url": request.url,
                "method": request.method,
                "headers": dict(request.headers),
                "timestamp": time.time(),
            })
        except Exception as e:
            logger.debug(f"Error capturing request: {e}")

    async def extract(self, page: Page, url: str,
                      selectors: dict[str, str] = None,
                      take_screenshot: bool = True) -> CaptureResult:
        """Extract all captured data from the page."""
        result = CaptureResult(url=url)
        start_time = time.time()

        try:
            # 1. HTML source
            result.html_source = await page.content()

            # 2. Page metadata
            result.title = await page.title()
            result.description = await page.evaluate("""
                () => {
                    const meta = document.querySelector('meta[name="description"]');
                    return meta ? meta.getAttribute('content') : '';
                }
            """)

            # 3. Open Graph tags
            og_tags = await page.evaluate("""
                () => {
                    const tags = {};
                    document.querySelectorAll('meta[property^="og:"]').forEach(el => {
                        tags[el.getAttribute('property')] = el.getAttribute('content');
                    });
                    return tags;
                }
            """)
            result.og_tags = og_tags or {}

            # 4. Structured data (JSON-LD)
            structured_data = await page.evaluate("""
                () => {
                    const data = [];
                    document.querySelectorAll('script[type="application/ld+json"]').forEach(el => {
                        try { data.push(JSON.parse(el.textContent)); } catch(e) {}
                    });
                    return data;
                }
            """)
            result.structured_data = structured_data or []

            # 5. CSS selector extractions
            if selectors:
                css_data = {}
                for name, selector in selectors.items():
                    try:
                        elements = await page.query_selector_all(selector)
                        if elements:
                            texts = []
                            for el in elements:
                                text = await el.text_content()
                                if text:
                                    texts.append(text.strip())
                            css_data[name] = texts if len(texts) > 1 else (texts[0] if texts else "")
                        else:
                            css_data[name] = ""
                    except Exception as e:
                        css_data[name] = f"ERROR: {e}"
                result.css_extractions = css_data

            # 6. API responses
            result.api_responses = self._api_responses.copy()

            # 7. Console messages
            result.console_messages = self._console_messages.copy()

            # 8. JS errors
            result.js_errors = self._js_errors.copy()

            # 9. Network log
            result.network_log = self._network_log.copy()

            # 10. Cookies
            context = page.context
            result.cookies = await context.cookies()

            # 11. Screenshot
            if take_screenshot:
                try:
                    screenshot_bytes = await page.screenshot(full_page=True)
                    result.screenshots.append(base64.b64encode(screenshot_bytes).decode())
                except Exception as e:
                    logger.debug(f"Screenshot failed: {e}")

            # 12. Convert to markdown
            result.markdown_content = self._html_to_markdown(result.html_source)

            # 13. Extract text content
            result.text_content = await page.evaluate("""
                () => document.body ? document.body.innerText : ''
            """)

        except Exception as e:
            logger.error(f"Error during data extraction: {e}")

        result.timing_ms = (time.time() - start_time) * 1000
        return result

    @staticmethod
    def _html_to_markdown(html: str) -> str:
        """Convert HTML to Markdown using markdownify."""
        try:
            from markdownify import markdownify
            return markdownify(html, heading_style="ATX", strip=["script", "style"])
        except ImportError:
            # Fallback: strip tags
            import re
            text = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL)
            text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL)
            text = re.sub(r'<[^>]+>', '', text)
            return text
