"""Crawlee integration for AnythingScraper Orchestra.

Crawlee provides Python-based web crawling/scraping with:
- HTTP-based crawling with Cheerio parser (fast, lightweight)
- Browser-based crawling with Playwright (for JS-heavy sites)
- Request queue management and auto-retry
- Session management and proxy rotation

Updated for crawlee Python SDK v0.5+ API.
"""

from __future__ import annotations
import asyncio
import logging
from typing import Optional
from core.models import ScrapeRequest, ScrapeResult, CaptureResult, BrowserType

logger = logging.getLogger(__name__)


class CrawleeScraper:
    """Crawlee-based scraper for structured crawling and scraping.

    Use cases:
    - Multi-page crawling (pagination, link following)
    - Structured data extraction (listings, articles, products)
    - Sites that need request queuing and deduplication
    - When request.follow_links or request.follow_pagination is enabled
    """

    def __init__(self):
        self._available = False
        self._crawlee_version = "unknown"
        try:
            import crawlee  # type: ignore
            self._crawlee_version = getattr(crawlee, '__version__', 'unknown')
            self._available = True
            logger.info(f"Crawlee integration available (v{self._crawlee_version})")
        except ImportError:
            logger.info("Crawlee not installed, crawling features will use fallback")

    @property
    def available(self) -> bool:
        return self._available

    async def scrape(self, request: ScrapeRequest, identity=None, profile=None) -> ScrapeResult:
        """Scrape using Crawlee for multi-page/structured crawling.

        Falls back to HTTP scraping if Crawlee is not available.
        Uses the modern crawlee Python SDK v0.5+ API with PlaywrightCrawler
        for JS-heavy sites or CheerioCrawler for lightweight HTTP-only scraping.
        """
        if not self._available:
            raise RuntimeError("Crawlee not available - use lightweight scraper instead")

        import time as _time
        start_time = _time.time()

        results = []
        max_requests = request.max_pages if request.follow_links or request.follow_pagination else 1

        try:
            # Try the modern crawlee v0.5+ API first
            results = await self._run_modern_crawlee(request, max_requests)
        except (ImportError, AttributeError, TypeError) as e:
            logger.warning(f"Modern Crawlee API failed, trying legacy: {e}")
            try:
                results = await self._run_legacy_crawlee(request, max_requests)
            except Exception as e2:
                logger.error(f"Legacy Crawlee also failed: {e2}")

        elapsed_ms = (_time.time() - start_time) * 1000

        # Build result from first page (primary)
        if results:
            primary = results[0]
            capture = CaptureResult(
                url=request.url,
                html_source=primary.get('html', ''),
                title=primary.get('title', ''),
            )

            # Convert HTML to markdown/text
            from pipeline.processor import DataProcessor
            capture.markdown_content = DataProcessor.to_markdown(capture)
            capture.text_content = DataProcessor.to_text(capture)

            # Process additional pages if any
            if len(results) > 1:
                capture.metadata['additional_pages'] = [
                    {'url': r.get('url', ''), 'title': r.get('title', '')}
                    for r in results[1:]
                ]
        else:
            capture = CaptureResult(url=request.url)

        return ScrapeResult(
            job_id="",
            url=request.url,
            status="completed" if results else "failed",
            capture=capture,
            browser_used="crawlee",
            anti_bot_detected="",
            evasion_strategy="crawlee_crawl",
            total_time_ms=elapsed_ms,
            attempts=1,
        )

    async def _run_modern_crawlee(self, request: ScrapeRequest, max_requests: int) -> list[dict]:
        """Run crawlee using the modern v0.5+ API with PlaywrightCrawler."""
        from crawlee.crawlers import PlaywrightCrawler, PlaywrightCrawlingContext  # type: ignore

        results = []

        async def handler(context: PlaywrightCrawlingContext) -> None:
            """Process each page crawled by Crawlee."""
            title = ""
            html = ""
            try:
                title = await context.page.title()
                html = await context.page.content()
            except Exception as e:
                logger.debug(f"Crawlee page extraction error: {e}")

            results.append({
                'url': context.request.url,
                'html': html,
                'title': title,
            })

            # Follow links if requested
            if request.follow_links and request.max_pages > len(results):
                await context.enqueue_links()

        crawler = PlaywrightCrawler(
            max_requests_per_crawl=max_requests,
            headless=True,
        )

        # Register the handler using decorator pattern
        crawler.router.default_handler(handler)

        await crawler.run([request.url])
        return results

    async def _run_legacy_crawlee(self, request: ScrapeRequest, max_requests: int) -> list[dict]:
        """Run crawlee using the legacy v0.4 API as fallback."""
        results = []

        try:
            # Try the older API
            from crawlee.crawlers import AsyncCrawler, AsyncCrawlingContext  # type: ignore
            from crawlee.request import Request  # type: ignore

            async def handler(context: AsyncCrawlingContext) -> None:
                title = ""
                html = ""
                if hasattr(context, 'page'):
                    try:
                        title = await context.page.title()
                        html = await context.page.content()
                    except Exception:
                        pass
                elif hasattr(context, 'soup'):
                    # Cheerio/BeautifulSoup context
                    html = str(context.soup)
                    title_tag = context.soup.find('title')
                    title = title_tag.get_text() if title_tag else ""

                results.append({
                    'url': context.request.url,
                    'html': html,
                    'title': title,
                })

                if request.follow_links and request.max_pages > len(results):
                    await context.enqueue_links()

            crawlee_request = Request(url=request.url)
            crawler = AsyncCrawler(
                max_requests_per_crawl=max_requests,
                request_handler=handler,
            )
            await crawler.run([crawlee_request])
        except ImportError:
            # Ultra-minimal fallback using httpx + BeautifulSoup
            logger.info("Crawlee imports failed, using httpx fallback for crawling")
            results = await self._http_crawl_fallback(request, max_requests)

        return results

    async def _http_crawl_fallback(self, request: ScrapeRequest, max_requests: int) -> list[dict]:
        """HTTP-based crawl fallback when crawlee is not available."""
        import httpx
        from bs4 import BeautifulSoup

        results = []
        visited = set()
        urls_to_visit = [request.url]

        async with httpx.AsyncClient(
            timeout=30.0, follow_redirects=True, http2=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            }
        ) as client:
            while urls_to_visit and len(results) < max_requests:
                url = urls_to_visit.pop(0)
                if url in visited:
                    continue
                visited.add(url)

                try:
                    resp = await client.get(url)
                    html = resp.text
                    soup = BeautifulSoup(html, 'html.parser')
                    title_tag = soup.find('title')
                    title = title_tag.get_text(strip=True) if title_tag else ""

                    results.append({
                        'url': url,
                        'html': html,
                        'title': title,
                    })

                    # Extract links for following
                    if request.follow_links:
                        for a_tag in soup.find_all('a', href=True):
                            href = a_tag['href']
                            if href.startswith('/') or (href.startswith('http') and request.url in href):
                                full_url = href if href.startswith('http') else f"{request.url.rstrip('/')}{href}"
                                if full_url not in visited:
                                    urls_to_visit.append(full_url)
                except Exception as e:
                    logger.debug(f"HTTP crawl failed for {url}: {e}")

        return results
