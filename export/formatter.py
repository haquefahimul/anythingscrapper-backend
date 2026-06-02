"""Export scraped data to multiple file formats."""

from __future__ import annotations
import os
from pathlib import Path
from datetime import datetime
from typing import Optional
from core.models import CaptureResult, OutputFormat
from pipeline.processor import DataProcessor
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class ExportFormatter:
    """Export scrape results to various file formats."""

    def __init__(self):
        self.settings = get_settings()
        self.export_dir = Path(self.settings.export_dir)
        self.export_dir.mkdir(parents=True, exist_ok=True)

    async def export(self, capture: CaptureResult, formats: list[OutputFormat],
                     job_id: str = "") -> dict[str, str]:
        """Export capture result to specified formats. Returns format -> filepath mapping."""
        exports = {}

        # Create job-specific subdirectory
        job_dir = self.export_dir / job_id if job_id else self.export_dir
        job_dir.mkdir(parents=True, exist_ok=True)

        # Sanitize filename
        base_name = self._sanitize_filename(capture.url)
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename_base = f"{base_name}_{timestamp}"

        for fmt in formats:
            try:
                filepath = await self._export_format(capture, fmt, job_dir, filename_base)
                if filepath:
                    exports[fmt.value] = filepath
            except Exception as e:
                logger.error(f"Export to {fmt.value} failed: {e}")

        return exports

    async def _export_format(self, capture: CaptureResult, fmt: OutputFormat,
                            output_dir: Path, filename_base: str) -> Optional[str]:
        """Export to a specific format."""
        processor = DataProcessor()

        if fmt == OutputFormat.HTML:
            content = processor.to_html(capture)
            filepath = output_dir / f"{filename_base}.html"
            filepath.write_text(content, encoding="utf-8")
            return str(filepath)

        elif fmt == OutputFormat.MARKDOWN:
            content = processor.to_markdown(capture)
            filepath = output_dir / f"{filename_base}.md"
            filepath.write_text(content, encoding="utf-8")
            return str(filepath)

        elif fmt == OutputFormat.TEXT:
            content = processor.to_text(capture)
            filepath = output_dir / f"{filename_base}.txt"
            filepath.write_text(content, encoding="utf-8")
            return str(filepath)

        elif fmt == OutputFormat.JSON:
            content = processor.to_json(capture)
            filepath = output_dir / f"{filename_base}.json"
            filepath.write_text(content, encoding="utf-8")
            return str(filepath)

        elif fmt == OutputFormat.CSV:
            content = processor.to_csv(capture)
            filepath = output_dir / f"{filename_base}.csv"
            filepath.write_text(content, encoding="utf-8")
            return str(filepath)

        elif fmt == OutputFormat.PDF:
            # Generate HTML for PDF, then try weasyprint
            html_content = processor.to_pdf_html(capture)
            try:
                from weasyprint import HTML
                filepath = output_dir / f"{filename_base}.pdf"
                HTML(string=html_content).write_pdf(str(filepath))
                return str(filepath)
            except ImportError:
                # Fallback: save as HTML with PDF-compatible styling
                filepath = output_dir / f"{filename_base}_pdf.html"
                filepath.write_text(html_content, encoding="utf-8")
                logger.warning("weasyprint not available, saved as HTML instead of PDF")
                return str(filepath)

        return None

    @staticmethod
    def _sanitize_filename(url: str) -> str:
        """Create a safe filename from a URL."""
        # Remove protocol and special characters
        name = url.replace("https://", "").replace("http://", "")
        name = name.replace("www.", "")
        name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        return name[:80]  # Limit length
