"""Enterprise Schema Extractor - Auto-detect structured data from scraped pages."""

from __future__ import annotations
import json
import re
import sqlite3
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

from core.models import DataSchema
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class SchemaExtractor:
    """Automatic data schema extraction from HTML content."""

    def __init__(self):
        self.settings = get_settings()
        self._db_path = Path(self.settings.db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS data_schemas (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    schema_type TEXT NOT NULL DEFAULT 'auto',
                    schema_data TEXT NOT NULL DEFAULT '{}',
                    detected_at TEXT NOT NULL,
                    last_updated TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_schema_url ON data_schemas(url)
            """)
            conn.commit()

    def extract_from_html(self, html: str, url: str = "") -> DataSchema:
        """Extract all structured data from HTML content."""
        schemas = {
            "json_ld": self._extract_json_ld(html),
            "open_graph": self._extract_open_graph(html),
            "microdata": self._extract_microdata(html),
            "meta_tags": self._extract_meta_tags(html),
            "tables": self._extract_tables(html),
            "lists": self._extract_lists(html),
        }

        # Remove empty schemas
        schemas = {k: v for k, v in schemas.items() if v}

        schema_id = str(uuid.uuid4())[:12]
        now = datetime.utcnow()

        schema = DataSchema(
            id=schema_id,
            url=url,
            schema_type="auto",
            schema_data=schemas,
            detected_at=now,
            last_updated=now,
        )

        # Save to DB
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO data_schemas (id, url, schema_type, schema_data, "
                "detected_at, last_updated) VALUES (?, ?, ?, ?, ?, ?)",
                (schema.id, schema.url, schema.schema_type,
                 json.dumps(schema.schema_data, default=str),
                 schema.detected_at.isoformat(),
                 schema.last_updated.isoformat())
            )
            conn.commit()

        return schema

    def _extract_json_ld(self, html: str) -> list[dict]:
        """Extract JSON-LD structured data."""
        results = []
        pattern = r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>'
        matches = re.findall(pattern, html, re.DOTALL | re.IGNORECASE)

        for match in matches:
            try:
                data = json.loads(match.strip())
                if isinstance(data, list):
                    results.extend(data)
                else:
                    results.append(data)
            except json.JSONDecodeError:
                continue

        return results

    def _extract_open_graph(self, html: str) -> dict:
        """Extract OpenGraph metadata."""
        og_data = {}
        pattern = r'<meta[^>]*property=["\']og:([^"\']+)["\'][^>]*content=["\']([^"\']*)["\']'
        matches = re.findall(pattern, html, re.IGNORECASE)

        for prop, content in matches:
            og_data[prop] = content

        # Also try content before property
        pattern2 = r'<meta[^>]*content=["\']([^"\']*)["\'][^>]*property=["\']og:([^"\']+)["\']'
        matches2 = re.findall(pattern2, html, re.IGNORECASE)

        for content, prop in matches2:
            if prop not in og_data:
                og_data[prop] = content

        return og_data

    def _extract_microdata(self, html: str) -> list[dict]:
        """Extract microdata itemscope elements."""
        results = []
        # Simplified microdata extraction
        pattern = r'itemscope[^>]*itemtype=["\']([^"\']+)["\']'
        types = re.findall(pattern, html, re.IGNORECASE)

        for item_type in types:
            item = {"@type": item_type.split("/")[-1], "properties": {}}

            # Extract itemprop within scope (simplified)
            prop_pattern = r'itemprop=["\']([^"\']+)["\'][^>]*(?:content=["\']([^"\']*)["\']|>([^<]*))'
            props = re.findall(prop_pattern, html, re.IGNORECASE)

            for prop_name, content, text in props[:20]:  # Limit props
                value = content or text.strip()
                if value:
                    item["properties"][prop_name] = value

            results.append(item)

        return results

    def _extract_meta_tags(self, html: str) -> dict:
        """Extract standard meta tags."""
        meta_data = {}

        # Title
        title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        if title_match:
            meta_data["title"] = title_match.group(1).strip()

        # Meta description
        desc_match = re.search(
            r'<meta[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']',
            html, re.IGNORECASE
        )
        if desc_match:
            meta_data["description"] = desc_match.group(1)

        # Meta keywords
        kw_match = re.search(
            r'<meta[^>]*name=["\']keywords["\'][^>]*content=["\']([^"\']*)["\']',
            html, re.IGNORECASE
        )
        if kw_match:
            meta_data["keywords"] = kw_match.group(1)

        # Canonical URL
        canon_match = re.search(
            r'<link[^>]*rel=["\']canonical["\'][^>]*href=["\']([^"\']*)["\']',
            html, re.IGNORECASE
        )
        if canon_match:
            meta_data["canonical_url"] = canon_match.group(1)

        return meta_data

    def _extract_tables(self, html: str) -> list[dict]:
        """Extract HTML table structures as schemas."""
        tables = []
        table_pattern = r'<table[^>]*>(.*?)</table>'
        table_matches = re.findall(table_pattern, html, re.DOTALL | re.IGNORECASE)

        for i, table_html in enumerate(table_matches[:5]):  # Max 5 tables
            # Extract headers
            headers = re.findall(r'<th[^>]*>(.*?)</th>', table_html, re.DOTALL | re.IGNORECASE)
            headers = [re.sub(r'<[^>]+>', '', h).strip() for h in headers]

            # Count rows
            rows = re.findall(r'<tr[^>]*>', table_html, re.IGNORECASE)

            if headers or rows:
                tables.append({
                    "index": i,
                    "headers": headers,
                    "row_count": len(rows) - (1 if headers else 0),
                })

        return tables

    def _extract_lists(self, html: str) -> list[dict]:
        """Extract list/repeater patterns (product lists, job listings, etc.)."""
        lists = []

        # Find UL/OL lists with class names suggesting structured data
        list_pattern = r'<(?:ul|ol)[^>]*class=["\']([^"\']*)["\'][^>]*>(.*?)</(?:ul|ol)>'
        list_matches = re.findall(list_pattern, html, re.DOTALL | re.IGNORECASE)

        for css_class, list_html in list_matches[:5]:
            items = re.findall(r'<li[^>]*>(.*?)</li>', list_html, re.DOTALL | re.IGNORECASE)
            item_count = len(items)

            if item_count >= 2:
                # Extract first item structure
                first_item = items[0] if items else ""
                # Get text content (strip tags)
                text = re.sub(r'<[^>]+>', ' ', first_item).strip()
                # Estimate structure from classes
                sub_elements = re.findall(r'class=["\']([^"\']*)["\']', first_item)

                lists.append({
                    "class": css_class,
                    "item_count": item_count,
                    "sample_text": text[:200],
                    "sub_element_classes": sub_elements[:10],
                })

        return lists

    def get_schema_for_url(self, url: str) -> Optional[DataSchema]:
        """Get the most recent schema for a URL."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM data_schemas WHERE url = ? ORDER BY detected_at DESC LIMIT 1",
                (url,)
            ).fetchone()

        if not row:
            return None

        return DataSchema(
            id=row["id"],
            url=row["url"],
            schema_type=row["schema_type"],
            schema_data=json.loads(row["schema_data"]) if isinstance(row["schema_data"], str) else row["schema_data"],
            detected_at=datetime.fromisoformat(row["detected_at"]) if row["detected_at"] else datetime.utcnow(),
            last_updated=datetime.fromisoformat(row["last_updated"]) if row["last_updated"] else datetime.utcnow(),
        )

    def list_schemas(self, limit: int = 20) -> list[DataSchema]:
        """List all detected schemas."""
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM data_schemas ORDER BY detected_at DESC LIMIT ?",
                (limit,)
            ).fetchall()

        return [
            DataSchema(
                id=row["id"],
                url=row["url"],
                schema_type=row["schema_type"],
                schema_data=json.loads(row["schema_data"]) if isinstance(row["schema_data"], str) else row["schema_data"],
                detected_at=datetime.fromisoformat(row["detected_at"]) if row["detected_at"] else datetime.utcnow(),
                last_updated=datetime.fromisoformat(row["last_updated"]) if row["last_updated"] else datetime.utcnow(),
            )
            for row in rows
        ]
