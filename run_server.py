#!/usr/bin/env python3
"""Robust startup script for AnythingScraper Orchestra API server."""

import sys
import os

# Add scraper-engine to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
import signal

def main():
    # Handle signals properly
    def handle_sigterm(signum, frame):
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle_sigterm)
    signal.signal(signal.SIGINT, handle_sigterm)

    from api.server import app
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info",
        timeout_keep_alive=30,
        access_log=True,
    )

if __name__ == "__main__":
    main()
