"""OODA Loop - Observe, Orient, Decide, Act adaptive response system."""

from __future__ import annotations
import logging
from datetime import datetime
from typing import Optional
from core.models import (
    Observation, Orientation, Decision, EvasionStrategy,
    BrowserType, AntiBotType, CaptureResult, ScrapingIdentity,
)
from stealth.anti_detection import detect_anti_bot, infer_detection_method, DefenseInDepth
from intelligence.immune_memory import ImmuneMemory
from core.config import get_settings

logger = logging.getLogger(__name__)


# Strategy templates for different anti-bot systems
STRATEGY_TEMPLATES = {
    AntiBotType.CLOUDFLARE: [
        EvasionStrategy(
            id="cf_chrome_basic",
            name="Chrome with stealth patches",
            browser_type=BrowserType.CHROMIUM,
            humanize=False,
            block_webrtc=True,
            confidence=0.8,
        ),
        EvasionStrategy(
            id="cf_chrome_humanize",
            name="Chrome with humanize + stealth",
            browser_type=BrowserType.CHROMIUM,
            humanize=True,
            humanize_config={"typing_delay": 70, "mouse_overshoot_chance": 0.15},
            block_webrtc=True,
            confidence=0.7,
        ),
        EvasionStrategy(
            id="cf_firefox_juggler",
            name="Firefox with Juggler isolation",
            browser_type=BrowserType.FIREFOX,
            humanize=False,
            block_webrtc=True,
            confidence=0.75,
        ),
        EvasionStrategy(
            id="cf_firefox_humanize",
            name="Firefox with humanize + block images",
            browser_type=BrowserType.FIREFOX,
            humanize=True,
            block_images=True,
            block_webrtc=True,
            confidence=0.65,
        ),
    ],
    AntiBotType.RECAPTCHA: [
        EvasionStrategy(
            id="rc_chrome_score",
            name="Chrome with reCAPTCHA score optimization",
            browser_type=BrowserType.CHROMIUM,
            humanize=True,
            humanize_config={"typing_delay": 100, "typing_pause_chance": 0.15},
            confidence=0.7,
        ),
        EvasionStrategy(
            id="rc_firefox_human",
            name="Firefox with deep humanization",
            browser_type=BrowserType.FIREFOX,
            humanize=True,
            humanize_config={"typing_delay": 120, "mouse_overshoot_chance": 0.2},
            confidence=0.6,
        ),
    ],
    AntiBotType.AKAMAI: [
        EvasionStrategy(
            id="ak_firefox_spidermonkey",
            name="Firefox (SpiderMonkey behavior match)",
            browser_type=BrowserType.FIREFOX,
            humanize=True,
            block_webrtc=True,
            confidence=0.75,
        ),
        EvasionStrategy(
            id="ak_chrome_tls",
            name="Chrome with TLS fingerprint match",
            browser_type=BrowserType.CHROMIUM,
            humanize=True,
            block_webrtc=True,
            confidence=0.65,
        ),
    ],
    AntiBotType.DATADOME: [
        EvasionStrategy(
            id="dd_chrome_stealth",
            name="Chrome with full stealth",
            browser_type=BrowserType.CHROMIUM,
            humanize=True,
            humanize_config={"typing_delay": 80},
            block_webrtc=True,
            block_images=True,
            confidence=0.6,
        ),
    ],
    AntiBotType.PERIMETERX: [
        EvasionStrategy(
            id="px_chrome_humanize",
            name="Chrome with behavioral mimicry",
            browser_type=BrowserType.CHROMIUM,
            humanize=True,
            humanize_config={"typing_delay": 90, "mouse_overshoot_chance": 0.2},
            block_webrtc=True,
            confidence=0.6,
        ),
    ],
    AntiBotType.KASADA: [
        EvasionStrategy(
            id="ks_firefox_deep",
            name="Firefox with deep stealth",
            browser_type=BrowserType.FIREFOX,
            humanize=True,
            block_webrtc=True,
            block_images=True,
            confidence=0.55,
        ),
    ],
    AntiBotType.GENERIC: [
        EvasionStrategy(
            id="gen_chrome_stealth",
            name="Chrome with stealth patches",
            browser_type=BrowserType.CHROMIUM,
            humanize=False,
            block_webrtc=True,
            confidence=0.7,
        ),
        EvasionStrategy(
            id="gen_firefox_stealth",
            name="Firefox with stealth",
            browser_type=BrowserType.FIREFOX,
            humanize=False,
            block_webrtc=True,
            confidence=0.65,
        ),
    ],
    AntiBotType.NONE: [
        EvasionStrategy(
            id="none_chrome_fast",
            name="Chrome fast mode",
            browser_type=BrowserType.CHROMIUM,
            humanize=False,
            confidence=0.9,
        ),
    ],
}


class OODALoop:
    """John Boyd's Observe-Orient-Decide-Act cycle for anti-bot response."""

    def __init__(self, memory: Optional[ImmuneMemory] = None):
        self.settings = get_settings()
        self.memory = memory or ImmuneMemory()
        self.cycle_count = 0

    async def observe(self, url: str, status_code: int, headers: dict,
                      body: str = "", js_errors: list[str] = None) -> Observation:
        """Phase 1: Gather all signals from the response."""
        body_patterns = []
        if body:
            # Extract key phrases from body
            for pattern in ["challenge", "captcha", "block", "verify", "browser", "bot", "cloudflare", "akamai"]:
                if pattern in body.lower():
                    body_patterns.append(pattern)

        challenge_detected = any(
            p in " ".join(body_patterns).lower()
            for p in ["challenge", "captcha", "verify", "bot"]
        )
        challenge_type = ""
        if challenge_detected:
            if "cloudflare" in " ".join(body_patterns).lower():
                challenge_type = "cloudflare_turnstile"
            elif "captcha" in " ".join(body_patterns).lower():
                challenge_type = "recaptcha"
            else:
                challenge_type = "generic_challenge"

        return Observation(
            url=url,
            status_code=status_code,
            headers=headers,
            body_patterns=body_patterns,
            response_time_ms=0,
            javascript_errors=js_errors or [],
            challenge_detected=challenge_detected,
            challenge_type=challenge_type,
        )

    def orient(self, observation: Observation) -> Orientation:
        """Phase 2: Make sense of observations using mental models."""
        # Layer 1: Identify anti-bot system
        anti_bot = detect_anti_bot(observation)

        # Layer 2: Infer detection method
        detection_method = infer_detection_method(observation)

        # Layer 3: Historical context from memory
        historical = ""
        memory_entries = self.memory.lookup(observation.url, anti_bot.value)
        if memory_entries:
            best = memory_entries[0]
            historical = f"Previous strategy '{best.get('strategy_id', '?')}' had confidence {best.get('confidence', 0):.2f}"

        # Layer 4: Assess threat level
        threat_level = "low"
        if observation.status_code == 403:
            threat_level = "high"
        elif observation.status_code == 429:
            threat_level = "medium"
        elif observation.challenge_detected:
            threat_level = "high"
        elif anti_bot != AntiBotType.NONE:
            threat_level = "medium"

        # Layer 5: Available countermeasures
        countermeasures = []
        templates = STRATEGY_TEMPLATES.get(anti_bot, STRATEGY_TEMPLATES[AntiBotType.GENERIC])
        for t in templates:
            countermeasures.append(t.name)

        return Orientation(
            threat_level=threat_level,
            anti_bot_system=anti_bot.value,
            detection_vector=detection_method,
            historical_context=historical,
            available_countermeasures=countermeasures,
        )

    def decide(self, orientation: Orientation) -> Decision:
        """Phase 3: Choose the best evasion strategy."""
        anti_bot_type = AntiBotType(orientation.anti_bot_system) if orientation.anti_bot_system else AntiBotType.GENERIC

        # Check memory for proven strategies first
        memory_entries = self.memory.lookup("", orientation.anti_bot_system)
        if memory_entries:
            best = memory_entries[0]
            if best.get("confidence", 0) > 0.7:
                strategy_id = best.get("strategy_id", "")
                return Decision(
                    action=f"use_memory_strategy_{strategy_id}",
                    rationale=f"Memory strategy with confidence {best['confidence']:.2f}: {best.get('strategy_name', '')}",
                    fallback="try_next_template",
                    strategy_id=strategy_id,
                )

        # Select from templates based on orientation
        templates = STRATEGY_TEMPLATES.get(anti_bot_type, STRATEGY_TEMPLATES[AntiBotType.GENERIC])

        # Pick highest confidence template
        best_template = max(templates, key=lambda t: t.confidence)

        return Decision(
            action=f"use_{best_template.id}",
            rationale=f"Selected '{best_template.name}' for {orientation.anti_bot_system} (threat: {orientation.threat_level})",
            fallback=templates[1].id if len(templates) > 1 else "abort",
            strategy_id=best_template.id,
        )

    async def act(self, decision: Decision, orientation: Orientation) -> EvasionStrategy:
        """Phase 4: Return the chosen evasion strategy."""
        anti_bot_type = AntiBotType(orientation.anti_bot_system) if orientation.anti_bot_system else AntiBotType.GENERIC

        # Find the strategy template
        templates = STRATEGY_TEMPLATES.get(anti_bot_type, STRATEGY_TEMPLATES[AntiBotType.GENERIC])

        for template in templates:
            if template.id == decision.strategy_id:
                return template

        # Default to first template
        return templates[0] if templates else STRATEGY_TEMPLATES[AntiBotType.NONE][0]

    async def execute_cycle(self, url: str, status_code: int, headers: dict,
                           body: str = "", js_errors: list[str] = None) -> EvasionStrategy:
        """Execute a full OODA cycle and return the chosen strategy."""
        self.cycle_count += 1

        observation = await self.observe(url, status_code, headers, body, js_errors)
        orientation = self.orient(observation)
        decision = self.decide(orientation)
        strategy = await self.act(decision, orientation)

        logger.info(
            f"OODA cycle #{self.cycle_count}: {observation.status_code} -> "
            f"{orientation.anti_bot_system} -> {decision.action}"
        )

        return strategy

    def record_result(self, url: str, anti_bot_type: str, strategy: EvasionStrategy, success: bool):
        """Record the result of executing a strategy back into memory."""
        self.memory.record(
            site=url,
            anti_bot_type=anti_bot_type,
            strategy_id=strategy.id,
            strategy_name=strategy.name,
            success=success,
            details={
                "browser_type": strategy.browser_type.value,
                "humanize": strategy.humanize,
                "block_webrtc": strategy.block_webrtc,
            },
        )
