"""Lightweight HTTP-based scraper as fallback when Playwright is not available or too resource-intensive."""

from __future__ import annotations
import asyncio
import time
import random
import json
from typing import Optional
from datetime import datetime

from core.models import (
    ScrapeRequest, ScrapeResult, CaptureResult, ScrapingIdentity,
    BrowserType, SiteProfile,
)
import logging

logger = logging.getLogger(__name__)


class LightweightScraper:
    """HTTP-based scraper using httpx for sites that don't require JS rendering.
    
    Used as a fallback when Playwright is too resource-intensive or unavailable.
    Supports stealth headers, cookie management, and identity binding.
    """

    def __init__(self):
        self._client = None

    async def _get_client(self, proxy_url: str = ""):
        if self._client is None or (proxy_url and not getattr(self._client, '_proxy_url', None)):
            # Close old client if switching proxy
            if self._client is not None:
                await self._client.aclose()
            import httpx
            kwargs = {
                "timeout": 30.0,
                "follow_redirects": True,
                "http2": True,
            }
            if proxy_url:
                kwargs["proxy"] = proxy_url
            self._client = httpx.AsyncClient(**kwargs)
            self._client._proxy_url = proxy_url  # Track proxy for reconnection
        return self._client

    async def scrape(
        self,
        request: ScrapeRequest,
        identity: Optional[ScrapingIdentity] = None,
        profile: Optional[SiteProfile] = None,
    ) -> Optional[ScrapeResult]:
        """Scrape a URL using HTTP requests with stealth headers."""
        start_time = time.time()
        # Pass proxy URL to client if identity has one
        proxy = request.proxy_url or ""
        if not proxy and identity and identity.proxy_url:
            proxy = identity.proxy_url
        client = await self._get_client(proxy_url=proxy)

        # Build stealth headers
        fp = identity.fingerprint if identity else None
        headers = {
            "User-Agent": fp.user_agent if fp else "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": f"{fp.locale},en;q=0.9" if fp else "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Sec-Ch-Ua": '"Chromium";v="125", "Google Chrome";v="125", "Not-A.Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": f'"{fp.os.capitalize()}"' if fp else '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
            "Cache-Control": "max-age=0",
        }

        # Add extra headers from profile
        if profile and profile.extra_headers:
            headers.update(profile.extra_headers)

        # Add cookies from identity
        cookies = {}
        if identity and identity.cookies:
            for cookie in identity.cookies:
                if cookie.get("name") and cookie.get("value"):
                    cookies[cookie["name"]] = cookie["value"]

        # Apply rate limiting
        if profile:
            delay = random.uniform(*profile.request_delay)
            await asyncio.sleep(min(delay, 2.0))  # Cap at 2s for HTTP

        try:
            # Make the request
            response = await client.get(
                request.url,
                headers=headers,
                cookies=cookies if cookies else None,
            )

            # Build capture result
            html_source = response.text
            title = ""
            description = ""
            og_tags = {}
            structured_data = []

            # Parse HTML for metadata
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html_source, 'html.parser')

                # Title
                title_tag = soup.find('title')
                if title_tag:
                    title = title_tag.get_text(strip=True)

                # Meta description
                meta_desc = soup.find('meta', attrs={'name': 'description'})
                if meta_desc:
                    description = meta_desc.get('content', '')

                # OG tags
                for tag in soup.find_all('meta', attrs={'property': lambda x: x and x.startswith('og:')}):
                    og_tags[tag.get('property', '')] = tag.get('content', '')

                # JSON-LD
                for script in soup.find_all('script', attrs={'type': 'application/ld+json'}):
                    try:
                        structured_data.append(json.loads(script.string))
                    except Exception:
                        pass

                # CSS selector extractions
                css_extractions = {}
                selectors = request.selectors or {}
                if profile and profile.selectors and not selectors:
                    selectors = profile.selectors

                for name, selector in selectors.items():
                    try:
                        elements = soup.select(selector)
                        if elements:
                            texts = [el.get_text(strip=True) for el in elements]
                            css_extractions[name] = texts if len(texts) > 1 else (texts[0] if texts else "")
                        else:
                            css_extractions[name] = ""
                    except Exception as e:
                        css_extractions[name] = f"ERROR: {e}"

            except ImportError:
                css_extractions = {}
                # Fallback: regex-based extraction
                import re
                title_match = re.search(r'<title[^>]*>(.*?)</title>', html_source, re.DOTALL | re.IGNORECASE)
                if title_match:
                    title = title_match.group(1).strip()

            # Convert to markdown
            markdown_content = ""
            text_content = ""
            try:
                from markdownify import markdownify
                markdown_content = markdownify(html_source, heading_style="ATX", strip=["script", "style"])
                # Also get plain text
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html_source, 'html.parser')
                for script in soup(["script", "style"]):
                    script.decompose()
                text_content = soup.get_text(separator="\n", strip=True)
            except Exception:
                text_content = html_source

            # Network log
            network_log = [{
                "type": "response",
                "url": str(response.url),
                "status": response.status_code,
                "content_type": response.headers.get("content-type", ""),
                "timestamp": time.time(),
            }]

            capture = CaptureResult(
                url=str(response.url),
                html_source=html_source,
                markdown_content=markdown_content,
                text_content=text_content[:500000],  # Limit text size
                title=title,
                description=description,
                og_tags=og_tags,
                api_responses=[],
                console_messages=[],
                js_errors=[],
                css_extractions=css_extractions,
                screenshots=[],
                cookies=[{"name": k, "value": v} for k, v in response.cookies.items()],
                network_log=network_log,
                structured_data=structured_data,
                metadata={
                    "method": "http",
                    "status_code": response.status_code,
                    "headers": dict(response.headers),
                },
                timing_ms=(time.time() - start_time) * 1000,
            )

            result = ScrapeResult(
                job_id="",
                url=request.url,
                status="completed",
                capture=capture,
                identity_used=identity.id if identity else None,
                browser_used="httpx",
                total_time_ms=(time.time() - start_time) * 1000,
            )

            return result

        except Exception as e:
            logger.error(f"HTTP scrape failed for {request.url}: {e}")
            raise

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
