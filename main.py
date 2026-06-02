#!/usr/bin/env python3
"""AnythingScraper Orchestra - Main entry point (Enterprise v2.0).

Start the FastAPI REST API server, MCP server, or both.
Supports --scheduler-only and --api-only modes.
"""

import asyncio
import argparse
import logging
import sys
import os

# Add scraper-engine to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.config import get_settings


def main():
    parser = argparse.ArgumentParser(description="AnythingScraper Orchestra v2.0")
    parser.add_argument(
        "command",
        choices=["api", "mcp", "both", "scheduler"],
        default="api",
        nargs="?",
        help="Which server to start: api (REST), mcp (MCP), both, or scheduler-only",
    )
    parser.add_argument("--host", default=None, help="API server host")
    parser.add_argument("--port", type=int, default=None, help="API server port")
    parser.add_argument("--log-level", default=None, help="Logging level")
    parser.add_argument("--workers", type=int, default=1, help="Uvicorn workers")

    args = parser.parse_args()
    settings = get_settings()

    # Override settings from args
    host = args.host or settings.api_host
    port = args.port or settings.api_port
    log_level = args.log_level or settings.log_level

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    logger = logging.getLogger(__name__)
    logger.info(f"Starting AnythingScraper Orchestra v2.0 - {args.command} mode")
    logger.info(f"Features: Dual-Browser Stealth, OODA Loop, Immune Memory, Scheduling, Analytics, Webhooks, MCP")

    if args.command in ("api", "both", "scheduler"):
        import uvicorn
        from api.server import app

        if args.command == "scheduler":
            logger.info("Starting in scheduler-only mode (scheduler + API)")
        else:
            logger.info(f"FastAPI server starting on {host}:{port}")

        uvicorn.run(
            app, host=host, port=port,
            log_level=log_level.lower(),
            workers=args.workers if args.workers > 1 else None,
        )

    elif args.command == "mcp":
        from mcp.server import MCPServer
        server = MCPServer()
        asyncio.run(server.run_stdio())


if __name__ == "__main__":
    main()
