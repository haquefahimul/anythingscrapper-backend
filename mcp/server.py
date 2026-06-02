"""MCP (Model Context Protocol) Server for AnythingScraper Orchestra - Enterprise Edition.

Enhanced MCP server with additional tools for scheduling, analytics,
proxy management, webhooks, and change detection.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Optional


class MCPServer:
    """Model Context Protocol server for scraping orchestration - Enterprise Edition.

    Enhanced tools:
        - scrape_url (existing, enhanced with all new params)
        - schedule_scrape (new - create scheduled job)
        - get_analytics (new - get analytics data)
        - manage_proxies (new - add/remove/list proxies)
        - create_webhook (new - create webhook)
        - check_site_changes (new - monitor for changes)
        - get_site_profile (existing)
        - list_jobs (existing, enhanced)
    """

    def __init__(self):
        self.orchestrator = None
        self._running = False

    async def initialize(self):
        """Initialize the orchestrator."""
        from core.engine import ScrapingOrchestrator
        self.orchestrator = ScrapingOrchestrator()
        await self.orchestrator.start()

    async def shutdown(self):
        """Shutdown the orchestrator."""
        if self.orchestrator:
            await self.orchestrator.stop()

    async def handle_request(self, request: dict) -> dict:
        """Handle a single MCP request."""
        method = request.get("method", "")
        params = request.get("params", {})
        request_id = request.get("id")

        try:
            if method == "initialize":
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {
                            "tools": {"listChanged": True},
                            "resources": {"subscribe": True},
                        },
                        "serverInfo": {
                            "name": "anything-scraper-orchestra",
                            "version": "2.0.0",
                        },
                    },
                }

            elif method == "tools/list":
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "tools": [
                            {
                                "name": "scrape_url",
                                "description": "Scrape a URL with stealth browsers and adaptive intelligence. Supports multiple output formats, proxy selection, retries, and scheduling.",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "url": {"type": "string", "description": "The URL to scrape"},
                                        "formats": {
                                            "type": "array",
                                            "items": {"type": "string", "enum": ["html", "markdown", "text", "json", "pdf", "csv"]},
                                            "description": "Output formats",
                                            "default": ["html", "markdown"],
                                        },
                                        "browser_type": {
                                            "type": "string",
                                            "enum": ["chromium", "firefox", "auto"],
                                            "default": "auto",
                                        },
                                        "humanize": {"type": "boolean", "default": False},
                                        "selectors": {
                                            "type": "object",
                                            "description": "CSS selectors to extract",
                                        },
                                        "javascript": {"type": "string", "description": "Custom JS to execute after page load"},
                                        "max_retries": {"type": "integer", "default": 3, "description": "Max retry attempts"},
                                        "proxy_tier": {
                                            "type": "string",
                                            "enum": ["datacenter", "residential", "mobile"],
                                            "description": "Proxy tier preference",
                                        },
                                        "javascript_enabled": {"type": "boolean", "default": True},
                                        "follow_pagination": {"type": "boolean", "default": False},
                                        "priority": {
                                            "type": "string",
                                            "enum": ["low", "normal", "high", "critical"],
                                            "default": "normal",
                                        },
                                    },
                                    "required": ["url"],
                                },
                            },
                            {
                                "name": "schedule_scrape",
                                "description": "Create a scheduled scrape job with cron expression",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string", "description": "Schedule name"},
                                        "cron_expression": {"type": "string", "description": "Cron expression (e.g. '*/30 * * * *')"},
                                        "url": {"type": "string", "description": "URL to scrape"},
                                        "formats": {
                                            "type": "array",
                                            "items": {"type": "string", "enum": ["html", "markdown", "text", "json", "pdf", "csv"]},
                                            "default": ["html", "markdown"],
                                        },
                                        "browser_type": {
                                            "type": "string",
                                            "enum": ["chromium", "firefox", "auto"],
                                            "default": "auto",
                                        },
                                    },
                                    "required": ["name", "cron_expression", "url"],
                                },
                            },
                            {
                                "name": "get_analytics",
                                "description": "Get analytics data - overview, per-site, or trends",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "type": {
                                            "type": "string",
                                            "enum": ["overview", "site", "trends", "strategies", "anti_bot"],
                                            "default": "overview",
                                            "description": "Type of analytics to retrieve",
                                        },
                                        "site": {"type": "string", "description": "Site domain (required for 'site' type)"},
                                        "period": {
                                            "type": "string",
                                            "enum": ["hourly", "daily", "weekly"],
                                            "default": "daily",
                                        },
                                        "days": {"type": "integer", "default": 30},
                                    },
                                },
                            },
                            {
                                "name": "manage_proxies",
                                "description": "Manage proxy pool - add, remove, list, or health check",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "action": {
                                            "type": "string",
                                            "enum": ["add", "remove", "list", "health_check", "stats"],
                                            "description": "Action to perform",
                                        },
                                        "url": {"type": "string", "description": "Proxy URL (for add)"},
                                        "proxy_type": {
                                            "type": "string",
                                            "enum": ["datacenter", "residential", "mobile"],
                                            "default": "datacenter",
                                        },
                                        "country": {"type": "string", "default": "US"},
                                        "proxy_id": {"type": "string", "description": "Proxy ID (for remove)"},
                                    },
                                    "required": ["action"],
                                },
                            },
                            {
                                "name": "create_webhook",
                                "description": "Create a webhook for event notifications",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "url": {"type": "string", "description": "Webhook endpoint URL"},
                                        "events": {
                                            "type": "array",
                                            "items": {
                                                "type": "string",
                                                "enum": [
                                                    "job.completed", "job.failed", "job.started",
                                                    "schedule.triggered", "site.changed", "proxy.down",
                                                ],
                                            },
                                            "description": "Events to subscribe to",
                                        },
                                    },
                                    "required": ["url", "events"],
                                },
                            },
                            {
                                "name": "check_site_changes",
                                "description": "Monitor a site for content changes",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "action": {
                                            "type": "string",
                                            "enum": ["add", "remove", "list", "check"],
                                            "description": "Action to perform",
                                        },
                                        "url": {"type": "string", "description": "URL to monitor (for add)"},
                                        "check_interval_minutes": {"type": "integer", "default": 60},
                                        "monitor_id": {"type": "string", "description": "Monitor ID (for remove/check)"},
                                    },
                                    "required": ["action"],
                                },
                            },
                            {
                                "name": "get_site_profile",
                                "description": "Get or detect a site profile for a URL",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "url": {"type": "string", "description": "URL to detect profile for"},
                                        "name": {"type": "string", "description": "Profile name to get"},
                                    },
                                },
                            },
                            {
                                "name": "list_jobs",
                                "description": "List scrape jobs with optional filters",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "limit": {"type": "integer", "default": 20},
                                        "status": {
                                            "type": "string",
                                            "enum": ["pending", "running", "completed", "failed", "cancelled"],
                                        },
                                        "priority": {
                                            "type": "string",
                                            "enum": ["low", "normal", "high", "critical"],
                                        },
                                    },
                                },
                            },
                            {
                                "name": "get_job_status",
                                "description": "Get the status and results of a scrape job",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "job_id": {"type": "string", "description": "Job ID"},
                                    },
                                    "required": ["job_id"],
                                },
                            },
                            {
                                "name": "list_profiles",
                                "description": "List all available site profiles with their configurations",
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                            {
                                "name": "create_profile",
                                "description": "Create a new site profile for targeted scraping",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string"},
                                        "domain": {"type": "string"},
                                        "difficulty": {"type": "string", "enum": ["easy", "medium", "hard", "extreme"]},
                                        "anti_bot": {"type": "string", "enum": ["none", "cloudflare", "recaptcha", "akamai", "datadome", "perimeterx", "kasada", "generic"]},
                                        "humanize": {"type": "boolean"},
                                        "selectors": {"type": "object"},
                                    },
                                    "required": ["name", "domain"],
                                },
                            },
                            {
                                "name": "get_scrape_stats",
                                "description": "Get system-wide scraping statistics",
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                            {
                                "name": "generate_fingerprint",
                                "description": "Generate a new browser fingerprint identity",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "seed": {"type": "integer", "description": "Optional seed for deterministic generation"},
                                        "target_url": {"type": "string", "description": "URL for chameleon camouflage"},
                                        "chameleon": {"type": "boolean", "description": "Match fingerprint to target demographics"},
                                    },
                                },
                            },
                        ],
                    },
                }

            elif method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments", {})

                result = await self._call_tool(tool_name, arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, default=str, indent=2)}],
                    },
                }

            elif method == "resources/list":
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "resources": [
                            {"uri": "scrape://stats", "name": "Scraping Statistics", "mimeType": "application/json"},
                            {"uri": "scrape://profiles", "name": "Site Profiles", "mimeType": "application/json"},
                            {"uri": "scrape://analytics", "name": "Analytics Overview", "mimeType": "application/json"},
                            {"uri": "scrape://schedules", "name": "Active Schedules", "mimeType": "application/json"},
                        ],
                    },
                }

            elif method == "resources/read":
                uri = params.get("uri", "")
                content = await self._read_resource(uri)
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(content, default=str, indent=2)}],
                    },
                }

            else:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }

        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32603, "message": str(e)},
            }

    async def _call_tool(self, tool_name: str, arguments: dict) -> Any:
        """Execute a tool call."""
        if not self.orchestrator:
            await self.initialize()

        if tool_name == "scrape_url":
            from core.models import ScrapeRequest, OutputFormat, BrowserType, JobPriority, ProxyTier
            formats = [OutputFormat(f) for f in arguments.get("formats", ["html", "markdown"])]
            proxy_tier_str = arguments.get("proxy_tier", "datacenter")
            request = ScrapeRequest(
                url=arguments["url"],
                output_formats=formats,
                browser_type=BrowserType(arguments.get("browser_type", "auto")),
                humanize=arguments.get("humanize"),
                selectors=arguments.get("selectors", {}),
                javascript=arguments.get("javascript"),
                max_retries=arguments.get("max_retries", 3),
                proxy_tier=ProxyTier(proxy_tier_str) if proxy_tier_str else ProxyTier.DATACENTER,
                javascript_enabled=arguments.get("javascript_enabled", True),
                follow_pagination=arguments.get("follow_pagination", False),
                priority=JobPriority(arguments.get("priority", "normal")),
            )
            job_id = await self.orchestrator.submit_job(request)

            # Wait for completion (with timeout)
            for _ in range(120):
                job = self.orchestrator.get_job(job_id)
                if job and job.status.value in ("completed", "failed", "cancelled"):
                    return job.model_dump(mode="json")
                await asyncio.sleep(1)
            return {"job_id": job_id, "status": "running", "message": "Job still in progress"}

        elif tool_name == "schedule_scrape":
            from core.models import ScrapeRequest, OutputFormat, BrowserType
            formats = [OutputFormat(f) for f in arguments.get("formats", ["html", "markdown"])]
            request = ScrapeRequest(
                url=arguments["url"],
                output_formats=formats,
                browser_type=BrowserType(arguments.get("browser_type", "auto")),
            )
            try:
                schedule = self.orchestrator.scheduler.add_schedule(
                    name=arguments["name"],
                    cron_expression=arguments["cron_expression"],
                    scrape_request=request,
                )
                return schedule.model_dump(mode="json")
            except ValueError as e:
                return {"error": str(e)}

        elif tool_name == "get_analytics":
            analytics_type = arguments.get("type", "overview")
            if analytics_type == "overview":
                return self.orchestrator.analytics.get_overview()
            elif analytics_type == "site":
                site = arguments.get("site", "")
                if not site:
                    return {"error": "site parameter required for 'site' type"}
                return self.orchestrator.analytics.get_site_analytics(site)
            elif analytics_type == "trends":
                return self.orchestrator.analytics.get_trend_data(
                    period=arguments.get("period", "daily"),
                    days=arguments.get("days", 30),
                )
            elif analytics_type == "strategies":
                return self.orchestrator.analytics.get_strategy_performance()
            elif analytics_type == "anti_bot":
                return self.orchestrator.analytics.get_anti_bot_stats()
            else:
                return {"error": f"Unknown analytics type: {analytics_type}"}

        elif tool_name == "manage_proxies":
            from core.models import ProxyTier
            action = arguments.get("action", "list")
            if action == "add":
                proxy = self.orchestrator.proxy_pool.add_proxy(
                    url=arguments["url"],
                    proxy_type=ProxyTier(arguments.get("proxy_type", "datacenter")),
                    country=arguments.get("country", "US"),
                )
                return proxy.model_dump(mode="json")
            elif action == "remove":
                success = self.orchestrator.proxy_pool.remove_proxy(arguments.get("proxy_id", ""))
                return {"removed": success}
            elif action == "list":
                proxies = self.orchestrator.proxy_pool.list_proxies()
                return [p.model_dump(mode="json") for p in proxies]
            elif action == "health_check":
                results = await self.orchestrator.proxy_pool.health_check_all()
                return results
            elif action == "stats":
                return self.orchestrator.proxy_pool.get_stats()
            else:
                return {"error": f"Unknown proxy action: {action}"}

        elif tool_name == "create_webhook":
            from core.models import WebhookEvent
            events = [WebhookEvent(e) for e in arguments.get("events", [])]
            if not events:
                events = [WebhookEvent.JOB_COMPLETED]
            webhook = self.orchestrator.webhook_manager.create_webhook(
                name=arguments.get("name", "MCP Webhook"),
                url=arguments["url"],
                events=events,
            )
            return webhook.model_dump(mode="json")

        elif tool_name == "check_site_changes":
            action = arguments.get("action", "list")
            if action == "add":
                monitor = self.orchestrator.change_detector.add_monitor(
                    url=arguments["url"],
                    name=arguments.get("name", ""),
                    check_interval_minutes=arguments.get("check_interval_minutes", 60),
                )
                return monitor.model_dump(mode="json")
            elif action == "remove":
                success = self.orchestrator.change_detector.remove_monitor(arguments.get("monitor_id", ""))
                return {"removed": success}
            elif action == "list":
                monitors = self.orchestrator.change_detector.list_monitors()
                return [m.model_dump(mode="json") for m in monitors]
            elif action == "check":
                monitor_id = arguments.get("monitor_id", "")
                # Note: check_changes requires new_content - return monitor status instead
                monitor = self.orchestrator.change_detector.get_monitor(monitor_id) if hasattr(self.orchestrator.change_detector, 'get_monitor') else None
                return monitor.model_dump(mode="json") if monitor else {"error": "Monitor not found"}
            else:
                return {"error": f"Unknown change detection action: {action}"}

        elif tool_name == "get_site_profile":
            url = arguments.get("url", "")
            name = arguments.get("name", "")
            if name:
                profile = self.orchestrator.profile_manager.get_profile(name)
            elif url:
                profile = self.orchestrator.profile_manager.detect_profile(url)
            else:
                return {"error": "Provide url or name"}
            return profile.model_dump(mode="json") if profile else {"detected": False}

        elif tool_name == "list_jobs":
            from core.models import JobState
            status = arguments.get("status")
            jobs = self.orchestrator.list_jobs(
                limit=arguments.get("limit", 20),
                status=status,
            )
            return [j.model_dump(mode="json") for j in jobs]

        elif tool_name == "get_job_status":
            job = self.orchestrator.get_job(arguments["job_id"])
            return job.model_dump(mode="json") if job else {"error": "Job not found"}

        elif tool_name == "list_profiles":
            profiles = self.orchestrator.profile_manager.list_profiles()
            return [p.model_dump(mode="json") for p in profiles]

        elif tool_name == "create_profile":
            from core.models import SiteProfile, Difficulty, AntiBotType, BrowserType
            profile = SiteProfile(
                name=arguments["name"],
                domain=arguments["domain"],
                difficulty=Difficulty(arguments.get("difficulty", "medium")),
                anti_bot=AntiBotType(arguments.get("anti_bot", "none")),
                humanize=arguments.get("humanize", False),
                selectors=arguments.get("selectors", {}),
            )
            created = self.orchestrator.profile_manager.create_profile(profile)
            return created.model_dump(mode="json")

        elif tool_name == "get_scrape_stats":
            stats = self.orchestrator.get_stats()
            return stats.model_dump(mode="json")

        elif tool_name == "generate_fingerprint":
            from stealth.fingerprint import FingerprintGenerator
            if arguments.get("chameleon") and arguments.get("target_url"):
                fp = FingerprintGenerator.generate_chameleon(arguments["target_url"])
            elif arguments.get("seed"):
                fp = FingerprintGenerator.generate(seed=arguments["seed"])
            else:
                fp = FingerprintGenerator.generate()
            return fp.model_dump(mode="json")

        else:
            return {"error": f"Unknown tool: {tool_name}"}

    async def _read_resource(self, uri: str) -> Any:
        """Read a resource."""
        if not self.orchestrator:
            await self.initialize()

        if uri == "scrape://stats":
            return self.orchestrator.get_stats().model_dump(mode="json")
        elif uri == "scrape://profiles":
            profiles = self.orchestrator.profile_manager.list_profiles()
            return [p.model_dump(mode="json") for p in profiles]
        elif uri == "scrape://analytics":
            return self.orchestrator.analytics.get_overview()
        elif uri == "scrape://schedules":
            schedules = self.orchestrator.scheduler.list_schedules()
            return [s.model_dump(mode="json") for s in schedules]
        elif uri.startswith("scrape://results/"):
            job_id = uri.split("/")[-1]
            job = self.orchestrator.get_job(job_id)
            return job.model_dump(mode="json") if job else {"error": "Not found"}
        elif uri.startswith("scrape://profiles/"):
            name = uri.split("/")[-1]
            profile = self.orchestrator.profile_manager.get_profile(name)
            return profile.model_dump(mode="json") if profile else {"error": "Not found"}
        return {"error": "Unknown resource"}

    async def run_stdio(self):
        """Run the MCP server on stdio."""
        self._running = True
        await self.initialize()

        while self._running:
            try:
                line = await asyncio.get_event_loop().run_in_executor(None, sys.stdin.readline)
                if not line:
                    break

                request = json.loads(line.strip())
                response = await self.handle_request(request)
                print(json.dumps(response), flush=True)

            except json.JSONDecodeError:
                error_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
                print(json.dumps(error_resp), flush=True)
            except Exception as e:
                error_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32603, "message": str(e)},
                }
                print(json.dumps(error_resp), flush=True)

        await self.shutdown()


def main():
    """Entry point for MCP server."""
    server = MCPServer()
    asyncio.run(server.run_stdio())


if __name__ == "__main__":
    main()
