"""Anti-detection: always-on defenses, defense-in-depth, and anti-bot detection."""

from __future__ import annotations
import re
import random
from typing import Optional
from core.models import Observation, AntiBotType


# ======================================================================
# Anti-Bot Detection - Identify what blocked us
# ======================================================================

ANTI_BOT_SIGNATURES = {
    AntiBotType.CLOUDFLARE: {
        "headers": ["cf-ray", "cf-cache-status", "server: cloudflare"],
        "body_patterns": [
            "challenge-platform", "cf-chl-bypass", "turnstile",
            "Checking your browser", "Please Wait... | Cloudflare",
            "cf-browser-verification", "ray id",
        ],
    },
    AntiBotType.RECAPTCHA: {
        "headers": [],
        "body_patterns": [
            "recaptcha", "g-recaptcha", "recaptcha-checkbox",
            "recaptcha-enterprise",
        ],
    },
    AntiBotType.AKAMAI: {
        "headers": ["akamai", "x-akamai"],
        "body_patterns": [
            "akamai", "AkamaiBmp", "_abck", "bm_sv",
        ],
    },
    AntiBotType.DATADOME: {
        "headers": ["x-datadome", "set-cookie: datadome"],
        "body_patterns": ["datadome", "DataDome"],
    },
    AntiBotType.PERIMETERX: {
        "headers": ["x-px3-enforcer", "_px3"],
        "body_patterns": ["perimeterx", "_px", "PX"],
    },
    AntiBotType.KASADA: {
        "headers": ["x-kpsdk", "x-kpsdk-ct"],
        "body_patterns": ["kasada", "kpsdk", "cdpKad"],
    },
}


def detect_anti_bot(observation: Observation) -> AntiBotType:
    """Identify which anti-bot system is in play from response signals."""
    header_str = " ".join(f"{k}: {v}".lower() for k, v in observation.headers.items())
    body_str = " ".join(observation.body_patterns).lower() if observation.body_patterns else ""

    for bot_type, sigs in ANTI_BOT_SIGNATURES.items():
        # Check headers
        for h_pattern in sigs.get("headers", []):
            if h_pattern.lower() in header_str:
                return bot_type
        # Check body
        for b_pattern in sigs.get("body_patterns", []):
            if b_pattern.lower() in body_str:
                return bot_type

    # Check status code patterns
    if observation.status_code == 403 and observation.challenge_detected:
        return AntiBotType.GENERIC
    if observation.status_code == 403:
        return AntiBotType.GENERIC

    return AntiBotType.NONE


def infer_detection_method(observation: Observation) -> str:
    """Infer the specific detection vector from observation."""
    patterns = []
    if observation.status_code == 403:
        patterns.append("http_403")
    if observation.challenge_detected:
        patterns.append(f"challenge_{observation.challenge_type}")
    if any("webdriver" in e.lower() for e in observation.javascript_errors):
        patterns.append("webdriver_detection")
    if any("tls" in e.lower() or "ssl" in e.lower() for e in observation.javascript_errors):
        patterns.append("tls_fingerprint")
    if any("canvas" in e.lower() for e in observation.javascript_errors):
        patterns.append("canvas_fingerprint")

    return "+".join(patterns) if patterns else "unknown"


# ======================================================================
# Innate Defense - Always-on anti-detection measures
# ======================================================================

def get_stealth_init_scripts() -> list[str]:
    """JavaScript injection scripts for always-on stealth defenses."""
    return [
        # 1. navigator.webdriver = false
        """
        Object.defineProperty(navigator, 'webdriver', { get: () => false });
        """,

        # 2. window.chrome presence (Chromium indicator)
        """
        if (!window.chrome) {
            window.chrome = {};
            window.chrome.runtime = { connect: function(){}, sendMessage: function(){} };
        }
        """,

        # 3. navigator.plugins populated
        """
        Object.defineProperty(navigator, 'plugins', {
            get: () => [
                { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
                { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
                { name: 'Native Client', filename: 'internal-nacl-plugin', description: '' },
                { name: 'PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
                { name: 'Shockwave Flash', filename: 'internal-flash', description: 'Shockwave Flash 32.0 r0' },
            ],
        });
        """,

        # 4. navigator.languages
        """
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
        """,

        # 5. Canvas noise injection
        """
        (function() {
            const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;
            HTMLCanvasElement.prototype.toDataURL = function(type) {
                const ctx = this.getContext('2d');
                if (ctx) {
                    const imageData = ctx.getImageData(0, 0, this.width, this.height);
                    for (let i = 0; i < imageData.data.length; i += 4) {
                        imageData.data[i] = imageData.data[i] ^ (Math.random() * 2);
                    }
                    ctx.putImageData(imageData, 0, 0);
                }
                return originalToDataURL.apply(this, arguments);
            };
        })();
        """,

        # 6. WebGL vendor/renderer spoofing
        """
        (function() {
            const getParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = function(param) {
                if (param === 37445) return 'NVIDIA Corporation';
                if (param === 37446) return 'GeForce GTX 1060';
                return getParameter.call(this, param);
            };
            if (typeof WebGL2RenderingContext !== 'undefined') {
                const getParameter2 = WebGL2RenderingContext.prototype.getParameter;
                WebGL2RenderingContext.prototype.getParameter = function(param) {
                    if (param === 37445) return 'NVIDIA Corporation';
                    if (param === 37446) return 'GeForce GTX 1060';
                    return getParameter2.call(this, param);
                };
            }
        })();
        """,

        # 7. Remove Playwright/automation markers
        """
        (function() {
            delete window.__playwright;
            delete window.__pw_manual;
            delete window.__PW_inspect;
            const originalQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (parameters) => (
                parameters.name === 'notifications' ?
                    Promise.resolve({ state: Notification.permission }) :
                    originalQuery(parameters)
            );
        })();
        """,

        # 8. Hardware concurrency & device memory
        """
        Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
        Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
        """,

        # 9. Override iframe contentWindow detection
        """
        (function() {
            const originalAttachShadow = Element.prototype.attachShadow;
            Element.prototype.attachShadow = function() {
                return originalAttachShadow.apply(this, arguments);
            };
        })();
        """,

        # 10. Fix toString for overridden methods
        """
        (function() {
            const nativeToString = Function.prototype.toString;
            const customFunctions = new Map();
            const customToString = function() {
                if (customFunctions.has(this)) return customFunctions.get(this);
                return nativeToString.call(this);
            };
            Function.prototype.toString = customToString;
            customFunctions.set(customToString, 'function toString() { [native code] }');
        })();
        """,
    ]


def get_tracking_block_rules() -> list[str]:
    """URL patterns to block (analytics, ads, tracking pixels)."""
    return [
        "**/google-analytics.com/**",
        "**/googletagmanager.com/**",
        "**/doubleclick.net/**",
        "**/facebook.com/tr",
        "**/connect.facebook.net/**",
        "**/analytics.**",
        "**/hotjar.com/**",
        "**/mixpanel.com/**",
        "**/segment.io/**",
        "**/amplitude.com/**",
        "**/newrelic.com/**",
        "**/sentry.io/**",
        "**/cloudflare.com/beacon/**",
        "**/cdn.mxpnl.com/**",
        "**/pixel.**",
        "**/tracking.**",
        "**/telemetry.**",
        "**/fingerprintjs.**",
        "**/fpjs.**",
        "**/botd.**",
        "**/captcha.**",
    ]


class DefenseInDepth:
    """7-layer defense assessment system."""

    LAYERS = [
        {"name": "network_concealment", "failure_mode": "ip_revealed"},
        {"name": "transport_authenticity", "failure_mode": "proxy_detected"},
        {"name": "identity_consistency", "failure_mode": "fingerprint_inconsistent"},
        {"name": "js_environment", "failure_mode": "automation_detected"},
        {"name": "behavioral_mimicry", "failure_mode": "behavioral_anomaly"},
        {"name": "temporal_randomization", "failure_mode": "statistical_detection"},
        {"name": "resilient_extraction", "failure_mode": "data_loss"},
    ]

    @classmethod
    def assess_breach(cls, error_signals: dict) -> tuple[int, Optional[dict]]:
        """When blocked, determine which defense layer(s) failed."""
        error_type = error_signals.get("type", "")
        error_msg = str(error_signals.get("message", "")).lower()

        for i, layer in enumerate(cls.LAYERS):
            if layer["failure_mode"] in error_type.lower():
                return i, layer
            if layer["failure_mode"].replace("_", " ") in error_msg:
                return i, layer

        # Heuristic mapping
        if "webdriver" in error_msg:
            return 3, cls.LAYERS[3]
        if "tls" in error_msg or "ja3" in error_msg:
            return 1, cls.LAYERS[1]
        if "fingerprint" in error_msg or "canvas" in error_msg:
            return 2, cls.LAYERS[2]
        if "proxy" in error_msg or "vpn" in error_msg:
            return 0, cls.LAYERS[0]
        if "behavior" in error_msg or "mouse" in error_msg:
            return 4, cls.LAYERS[4]
        if "rate" in error_msg or "speed" in error_msg:
            return 5, cls.LAYERS[5]

        return -1, None
