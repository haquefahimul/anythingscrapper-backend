"""Pheromone-based stigmergic coordination for multi-scraper intelligence."""

from __future__ import annotations
import json
import time
import random
from pathlib import Path
from typing import Optional
from core.config import get_settings
import logging

logger = logging.getLogger(__name__)


class PheromoneCoordinator:
    """Ant-colony-inspired coordination through shared environment (file-based)."""

    def __init__(self):
        self.settings = get_settings()
        self._storage_path = Path(self.settings.storage_dir) / "pheromones.json"
        self._pheromones: dict = {}
        self._load()

    def _load(self):
        """Load pheromone data from disk."""
        if self._storage_path.exists():
            try:
                self._pheromones = json.loads(self._storage_path.read_text())
            except Exception:
                self._pheromones = {}

    def _save(self):
        """Persist pheromones to disk."""
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._storage_path.write_text(json.dumps(self._pheromones, indent=2))

    def deposit(self, site: str, strategy_id: str, success: bool, strength: float = 1.0):
        """Deposit pheromone after completing a scrape task."""
        key = f"{site}::{strategy_id}"

        if key not in self._pheromones:
            self._pheromones[key] = {
                "site": site,
                "strategy_id": strategy_id,
                "strength": 0.0,
                "last_updated": time.time(),
            }

        entry = self._pheromones[key]

        if success:
            entry["strength"] += strength
        else:
            entry["strength"] -= strength * 0.5

        # Clamp
        entry["strength"] = max(-5.0, min(20.0, entry["strength"]))
        entry["last_updated"] = time.time()

        self._save()

    def sense(self, site: str) -> dict[str, float]:
        """Sense pheromones for a site before choosing strategy."""
        self._evaporate()

        trails = {}
        for key, entry in self._pheromones.items():
            if entry["site"] == site:
                trails[entry["strategy_id"]] = entry["strength"]

        return trails

    def choose_strategy(self, site: str, available_strategies: list[str]) -> Optional[str]:
        """Choose strategy based on pheromone strength + exploration factor."""
        trails = self.sense(site)

        if not available_strategies:
            return None

        # Calculate probabilities (pheromone-based + exploration bonus)
        probabilities = {}
        total = 0.0

        for strategy_id in available_strategies:
            pheromone = trails.get(strategy_id, 0.1)  # Small default for unknown paths
            exploration_bonus = 0.1 if strategy_id not in trails else 0.01
            probabilities[strategy_id] = max(0.01, pheromone + exploration_bonus)
            total += probabilities[strategy_id]

        # Normalize
        if total > 0:
            for sid in probabilities:
                probabilities[sid] /= total

        # Roulette wheel selection
        chosen = random.choices(
            list(probabilities.keys()),
            weights=list(probabilities.values()),
            k=1,
        )[0]

        return chosen

    def _evaporate(self):
        """Evaporate old pheromones over time."""
        now = time.time()
        half_life = self.settings.pheromone_half_life
        decay_factor = 0.5 ** (1.0 / half_life)  # Per-second decay

        to_remove = []
        for key, entry in self._pheromones.items():
            age = now - entry.get("last_updated", now)
            # Exponential decay
            entry["strength"] *= decay_factor ** min(age, 86400)

            if entry["strength"] < 0.01:
                to_remove.append(key)

        for key in to_remove:
            del self._pheromones[key]

        self._save()

    def get_all_pheromones(self) -> dict:
        """Get all pheromone data for display."""
        self._evaporate()
        return self._pheromones

    def get_site_summary(self, site: str) -> dict:
        """Get pheromone summary for a specific site."""
        trails = self.sense(site)
        if not trails:
            return {"site": site, "strategies_tested": 0, "best_strategy": None}

        best = max(trails.items(), key=lambda x: x[1])
        return {
            "site": site,
            "strategies_tested": len(trails),
            "best_strategy": best[0],
            "best_strength": best[1],
        }
