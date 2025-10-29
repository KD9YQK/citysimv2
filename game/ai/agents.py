# game/ai/agents.py
"""
AI Agents — autonomous governors that observe, decide, and act.

Enhancements:
- Personality profiles (balanced, expansionist, frugal, opportunist)
- Randomized behavioral variance
- Config-driven modifier blending
- Sleep system retained for pacing and realism
"""

from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
from pathlib import Path
from typing import Dict, List, Any

from utils.config import load_yaml
from utils.db import Database
from utils.logger import AsyncDBLogger

AI_CONFIG_PATH = Path("./config/ai.yaml")


class AIAgent:
    def __init__(self, db: Database, logger: AsyncDBLogger, city_core, player_id: str, config: dict):
        self.db = db
        self.logger = logger
        self.city_core = city_core
        self.player_id = player_id

        # Assign a personality profile (random for now)
        profiles = config.get("profiles", {"balanced": {}})
        self.profile_name = random.choice(list(profiles.keys()))
        profile_cfg = profiles.get(self.profile_name, {})
        self.cfg = self._merge_profile(config, profile_cfg)

        # Internal state
        self.last_decision_tick: int = 0
        self.fatigue: float = 0.0
        self.sleep_until: int = 0

        # Random seed variance to ensure stable yet distinct behavior
        self.randomness = float(self.cfg.get("randomness", 0.0))

    # ------------------------------------------------------------------ #
    @staticmethod
    def _merge_profile(base: dict, profile: dict) -> dict:
        """Merge base AI config with personality-specific overrides."""
        merged = dict(base)
        for section in ("weights", "thresholds", "sleep"):
            base_section = base.get(section, {})
            profile_section = profile.get(section, {})
            merged[section] = {**base_section, **profile_section}
        if "randomness" in profile:
            merged["randomness"] = profile["randomness"]
        return merged

    # ------------------------------------------------------------------ #
    async def think_and_act(self, world_tick: int) -> None:
        """Main reasoning loop executed by manage_ai_agents()."""
        if self.cfg.get("sleep", {}).get("enabled", True):
            if world_tick < self.sleep_until:
                await self._decay_fatigue()
                return

        decision_interval = int(self.cfg.get("decision_interval", 5))
        if (world_tick - self.last_decision_tick) < decision_interval:
            return

        self.last_decision_tick = world_tick

        # Evaluate city snapshot
        snapshot = await self._snapshot_city()
        actions = await self._evaluate(snapshot)

        if not actions:
            await self._increase_fatigue(0.05)
            return

        # Issue each command to the DB
        for act in actions:
            await self._submit_command(act["type"], act["payload"])
            await self.logger.info(
                "AI decision issued",
                player_id=self.player_id,
                profile=self.profile_name,
                action=act,
                fatigue=round(self.fatigue, 2)
            )

        await self._increase_fatigue(0.1 * len(actions))
        await self._maybe_sleep(world_tick)

    # ------------------------------------------------------------------ #
    async def _snapshot_city(self) -> Dict[str, Any]:
        """Build a snapshot of current city state for reasoning."""
        resources = await self.city_core.resources.get_resources(self.player_id)
        buildings = {
            name: {
                "level": b.level,
                "is_under_construction": b.is_under_construction
            }
            for name, b in self.city_core.buildings.buildings.items()
        }
        return {
            "population": self.city_core.population,
            "cap": self.city_core.base_cap,
            "resources": resources,
            "buildings": buildings,
        }

    # ------------------------------------------------------------------ #
    async def _evaluate(self, snapshot: dict) -> List[dict]:
        """Weighted decision heuristic modulated by personality."""
        actions: List[dict] = []
        thr = self.cfg.get("thresholds", {})
        wts = self.cfg.get("weights", {})

        pop = snapshot["population"]
        cap = snapshot["cap"]
        res = snapshot["resources"]

        food = res.get("food", 0)
        food_ratio = food / (pop * thr.get("food_ratio", 0.8) + 1)
        housing_ratio = cap / (pop + 1)

        # Add personality-driven randomness
        rand_factor = 1 + random.uniform(-self.randomness, self.randomness)

        # Food shortage
        if food_ratio < 1.0:
            score = wts.get("build_food", 1.0) * (1 - food_ratio) * rand_factor
            if score > 0.2:
                actions.append({
                    "type": "BUILD",
                    "payload": {"building_type": "farm"},
                    "reason": f"Food ratio low ({round(food_ratio,2)}) [profile={self.profile_name}]"
                })

        # Housing shortage
        if housing_ratio < thr.get("housing_ratio", 0.9):
            score = wts.get("build_housing", 0.8) * (1 - housing_ratio) * rand_factor
            if score > 0.2:
                actions.append({
                    "type": "BUILD",
                    "payload": {"building_type": "house"},
                    "reason": f"Housing ratio low ({round(housing_ratio,2)}) [profile={self.profile_name}]"
                })

        return actions

    # ------------------------------------------------------------------ #
    async def _submit_command(self, cmd_type: str, payload: dict) -> None:
        """Insert a new command row into DB."""
        now = int(time.time() * 1000)
        cmd = (
            uuid.uuid4().hex,
            now,
            self.player_id,
            cmd_type,
            json.dumps(payload),
            None,  # tick_target
            0,     # processed
            None,
            None,
        )
        await self.db.execute(
            "INSERT INTO commands (id, ts, actor, type, payload, tick_target, processed, processed_ts, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            if self.db.cfg.driver == "sqlite" else
            "INSERT INTO commands (id, ts, actor, type, payload, tick_target, processed, processed_ts, error) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
            cmd,
        )

    # ------------------------------------------------------------------ #
    async def _increase_fatigue(self, amount: float) -> None:
        self.fatigue = min(1.0, self.fatigue + amount)

    async def _decay_fatigue(self) -> None:
        decay = float(self.cfg.get("sleep", {}).get("fatigue_decay", 0.02))
        self.fatigue = max(0.0, self.fatigue - decay)

    async def _maybe_sleep(self, world_tick: int) -> None:
        """Trigger a sleep window if fatigue crosses threshold."""
        if self.fatigue < 1.0:
            return
        sleep_cfg = self.cfg.get("sleep", {})
        min_ticks = int(sleep_cfg.get("min_sleep_ticks", 3))
        max_ticks = int(sleep_cfg.get("max_sleep_ticks", 10))
        duration = random.randint(min_ticks, max_ticks)
        self.sleep_until = world_tick + duration
        self.fatigue = 0.0
        await self.logger.info(
            "AI entering sleep",
            player_id=self.player_id,
            profile=self.profile_name,
            until=self.sleep_until,
            duration=duration
        )
