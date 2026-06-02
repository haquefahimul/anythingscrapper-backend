"""Data processing - HTML to various formats, structured data extraction."""

from __future__ import annotations
import json
import re
import csv
import io
from typing import Any, Optional
from core.models import CaptureResult
import logging

logger = logging.getLogger(__name__)


class DataProcessor:
    """Process and transform scraped data into various formats."""

    @staticmethod
    def to_markdown(capture: CaptureResult) -> str:
        """Convert capture result to Markdown format."""
        parts = []

        # Title
        if capture.title:
            parts.append(f"# {capture.title}\n")

        # Metadata
        parts.append(f"**URL:** {capture.url}")
        if capture.description:
            parts.append(f"**Description:** {capture.description}")

        # OG Tags
        if capture.og_tags:
            parts.append("\n## Open Graph Metadata\n")
            for key, value in capture.og_tags.items():
                parts.append(f"- **{key}**: {value}")

        # Main content - use pre-existing markdown if available, otherwise convert from HTML
        markdown_content = capture.markdown_content
        if not markdown_content and capture.html_source:
            # Convert HTML to markdown on the fly
            try:
                from markdownify import markdownify as md
                markdown_content = md(capture.html_source, heading_style="ATX", strip=["script", "style"])
            except ImportError:
                # Fallback: strip tags with regex
                import re
                text = re.sub(r'<script[^>]*>.*?</script>', '', capture.html_source, flags=re.DOTALL | re.IGNORECASE)
                text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
                text = re.sub(r'<[^>]+>', ' ', text)
                markdown_content = text.strip()

        if markdown_content:
            # Limit size
            content = markdown_content
            if len(content) > 100000:
                content = content[:100000] + "\n\n... (truncated)"
            parts.append(f"\n## Content\n\n{content}")

        # Structured data
        if capture.structured_data:
            parts.append("\n## Structured Data\n")
            for sd in capture.structured_data:
                parts.append(f"```json\n{json.dumps(sd, indent=2, ensure_ascii=False)[:5000]}\n```")

        # CSS extractions
        if capture.css_extractions:
            parts.append("\n## Extracted Data\n")
            for name, value in capture.css_extractions.items():
                parts.append(f"### {name}\n{value}\n")

        # API responses summary
        if capture.api_responses:
            parts.append(f"\n## API Responses ({len(capture.api_responses)} captured)\n")
            for resp in capture.api_responses[:20]:
                parts.append(f"- {resp.get('status', '?')} {resp.get('url', '?')} ({resp.get('content_type', '?')})")

        return "\n".join(parts)

    @staticmethod
    def to_text(capture: CaptureResult) -> str:
        """Convert capture result to plain text."""
        parts = []

        if capture.title:
            parts.append(capture.title)
            parts.append("=" * len(capture.title))

        parts.append(f"URL: {capture.url}")
        if capture.description:
            parts.append(f"Description: {capture.description}")

        # Use pre-existing text if available, otherwise extract from HTML
        text_content = capture.text_content
        if not text_content and capture.html_source:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(capture.html_source, 'html.parser')
                for tag in soup(["script", "style"]):
                    tag.decompose()
                text_content = soup.get_text(separator="\n", strip=True)
            except ImportError:
                import re
                text = re.sub(r'<script[^>]*>.*?</script>', '', capture.html_source, flags=re.DOTALL | re.IGNORECASE)
                text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
                text = re.sub(r'<[^>]+>', ' ', text)
                text_content = text.strip()

        if text_content:
            content = text_content
            if len(content) > 200000:
                content = content[:200000] + "\n... (truncated)"
            parts.append(content)

        return "\n\n".join(parts)

    @staticmethod
    def to_html(capture: CaptureResult) -> str:
        """Return cleaned HTML source."""
        html = capture.html_source
        # Remove script and style tags for cleaner output
        html = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r'<style[^>]*>.*?</style>', '', html, flags=re.DOTALL | re.IGNORECASE)
        return html

    @staticmethod
    def to_json(capture: CaptureResult) -> str:
        """Convert capture result to structured JSON."""
        data = {
            "url": capture.url,
            "title": capture.title,
            "description": capture.description,
            "og_tags": capture.og_tags,
            "structured_data": capture.structured_data,
            "css_extractions": capture.css_extractions,
            "cookies": capture.cookies,
            "api_responses_summary": [
                {"url": r.get("url"), "status": r.get("status"), "content_type": r.get("content_type")}
                for r in capture.api_responses[:50]
            ],
            "network_log_summary": [
                {"url": r.get("url"), "type": r.get("type"), "method": r.get("method", "")}
                for r in capture.network_log[:100]
            ],
            "js_errors": capture.js_errors,
            "timing_ms": capture.timing_ms,
            "metadata": capture.metadata,
        }
        return json.dumps(data, indent=2, ensure_ascii=False, default=str)

    @staticmethod
    def to_csv(capture: CaptureResult) -> str:
        """Convert CSS extractions or structured data to CSV."""
        output = io.StringIO()
        writer = csv.writer(output)

        if capture.css_extractions:
            # Headers
            headers = list(capture.css_extractions.keys())
            writer.writerow(headers)
            # Values
            values = []
            for h in headers:
                val = capture.css_extractions[h]
                if isinstance(val, list):
                    values.append(" | ".join(str(v) for v in val))
                else:
                    values.append(str(val))
            writer.writerow(values)
        elif capture.structured_data:
            # Flatten first structured data entry
            if capture.structured_data:
                sd = capture.structured_data[0]
                flat = DataProcessor._flatten_dict(sd)
                writer.writerow(list(flat.keys()))
                writer.writerow(list(flat.values()))
        else:
            writer.writerow(["url", "title", "description"])
            writer.writerow([capture.url, capture.title, capture.description])

        return output.getvalue()

    @staticmethod
    def to_pdf_html(capture: CaptureResult) -> str:
        """Generate HTML suitable for PDF conversion."""
        markdown = DataProcessor.to_markdown(capture)
        # Simple HTML wrapper for PDF generation
        html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>{capture.title or capture.url}</title>
    <style>
        body {{ font-family: 'Segoe UI', Arial, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; }}
        h1 {{ color: #1a1a1a; border-bottom: 2px solid #333; padding-bottom: 10px; }}
        h2 {{ color: #333; margin-top: 30px; }}
        code {{ background: #f4f4f4; padding: 2px 6px; border-radius: 3px; font-size: 0.9em; }}
        pre {{ background: #f4f4f4; padding: 15px; border-radius: 5px; overflow-x: auto; }}
        a {{ color: #0066cc; }}
        .meta {{ color: #666; font-size: 0.9em; margin-bottom: 20px; }}
    </style>
</head>
<body>
    <h1>{capture.title or 'Scrape Result'}</h1>
    <div class="meta">
        <p>URL: <a href="{capture.url}">{capture.url}</a></p>
        {f'<p>Description: {capture.description}</p>' if capture.description else ''}
    </div>
    <hr>
    <div>{markdown.replace(chr(10), '<br>')}</div>
</body>
</html>"""
        return html

    @staticmethod
    def _flatten_dict(d: dict, parent_key: str = '', sep: str = '_') -> dict:
        """Flatten a nested dictionary."""
        items = []
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict):
                items.extend(DataProcessor._flatten_dict(v, new_key, sep).items())
            elif isinstance(v, list):
                items.append((new_key, json.dumps(v, default=str)))
            else:
                items.append((new_key, v))
        return dict(items)
