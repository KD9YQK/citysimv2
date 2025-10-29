# game/city/buildings.py
"""
Building system — governs construction, upgrades, and systemic production for each city.

Design:
- Each building represents an entire *system* (e.g., Agriculture, Housing), not discrete structures.
- Construction takes multiple ticks to complete and scales in cost/time with level.
- Supports prerequisites between systems (e.g., Walls require Housing ≥ 3).
- Fully asynchronous, idempotent, and integrated with ResourceManager + Database.
"""

from __future__ import annotations
from pathlib import Path
from typing import Dict

from utils.db import Database
from utils.logger import AsyncDBLogger
from game.economy.resources import ResourceManager

BUILDING_CONFIG_PATH = Path("./config/buildings.yaml")


# --------------------------------------------------------------------------- #
class BuildingTemplate:
    def __init__(self, name: str, data: dict):
        self.name = name
        self.role = data.get("role")
        self.category = data.get("category")
        self.required = data.get("required", {})
        self.base_cost = data.get("base_cost", {})
        self.base_output = data.get("base_output", {})
        self.base_upkeep = data.get("base_upkeep", {})
        self.base_modifiers = data.get("base_modifiers", {})
        self.scaling = data.get("scaling", {})
        self.build_time = data.get("build_time", 1)
        self.build_time_scale = data.get("build_time_scale", 1.0)
        self.max_level = data.get("max_level", 10)

    # -------------------------- Scaling ----------------------------------- #
    def _scaled_dict(self, base: dict[str, float], level: int) -> dict[str, float]:
        if not base or level <= 0:
            return {}
        lrate = self.scaling.get("linear_rate", 0.0)
        efactor = self.scaling.get("exp_factor", 1.0)
        epower = self.scaling.get("exp_power", 1.0)
        multiplier = (1 + lrate * (level - 1)) * (efactor ** ((level - 1) ** epower))
        return {k: round(v * multiplier, 2) for k, v in base.items()}

    def get_cost(self, level: int) -> dict[str, float]:
        return self._scaled_dict(self.base_cost, level)

    def get_output(self, level: int) -> dict[str, float]:
        return self._scaled_dict(self.base_output, level)

    def get_upkeep(self, level: int) -> dict[str, float]:
        return self._scaled_dict(self.base_upkeep, level)

    def get_modifiers(self, level: int) -> dict[str, float]:
        return self._scaled_dict(self.base_modifiers, level)

    def get_build_time(self, level: int) -> int:
        return int(self.build_time * (self.build_time_scale ** (level - 1)))


# --------------------------------------------------------------------------- #
class PlayerBuilding:
    def __init__(self, player_id: str, template: BuildingTemplate, record: dict):
        self.player_id = player_id
        self.template = template
        self.level: int = int(record.get("level", 0))
        self.is_under_construction: bool = bool(record.get("is_under_construction", False))
        self.ticks_remaining: int = int(record.get("ticks_remaining", 0))

    def can_upgrade(self, all_buildings: Dict[str, "PlayerBuilding"]) -> bool:
        if self.level >= self.template.max_level or self.is_under_construction:
            return False
        # check prerequisites
        for req, req_level in self.template.required.items():
            b = all_buildings.get(req)
            if not b or b.level < req_level:
                return False
        return True

    def start_construction(self) -> None:
        self.is_under_construction = True
        self.ticks_remaining = self.template.get_build_time(self.level + 1)

    def tick(self) -> bool:
        """Progress construction timer; returns True if level-up completed."""
        if self.is_under_construction:
            self.ticks_remaining -= 1
            if self.ticks_remaining <= 0:
                self.level += 1
                self.is_under_construction = False
                self.ticks_remaining = 0
                return True
        return False

    def outputs(self) -> dict[str, float]:
        return self.template.get_output(self.level)

    def upkeep(self) -> dict[str, float]:
        return self.template.get_upkeep(self.level)

    def modifiers(self) -> dict[str, float]:
        return self.template.get_modifiers(self.level)


# --------------------------------------------------------------------------- #
class BuildingManager:
    def __init__(self, db: Database, logger: AsyncDBLogger, resources: ResourceManager,
                 player_id: str, templates: Dict[str, BuildingTemplate]):
        self.db = db
        self.logger = logger
        self.resources = resources
        self.player_id = player_id
        self.templates = templates
        self.buildings: Dict[str, PlayerBuilding] = {}

    # -------------------------- Initialization ----------------------------- #
    async def load_state(self) -> None:
        rows = await self.db.fetch_all(
            "SELECT * FROM player_buildings WHERE player_id = ?"
            if self.db.cfg.driver == "sqlite" else
            "SELECT * FROM player_buildings WHERE player_id = $1",
            (self.player_id,)
        )
        existing = {r["building_type"]: r for r in rows}
        for name, tpl in self.templates.items():
            record = existing.get(name, {})
            self.buildings[name] = PlayerBuilding(self.player_id, tpl, record)
            # Initialize missing rows
            if name not in existing:
                await self.db.execute(
                    "INSERT INTO player_buildings (player_id, building_type, level, is_under_construction, ticks_remaining) VALUES (?, ?, 0, 0, 0)"
                    if self.db.cfg.driver == "sqlite" else
                    "INSERT INTO player_buildings (player_id, building_type, level, is_under_construction, ticks_remaining) VALUES ($1, $2, 0, 0, 0)",
                    (self.player_id, name)
                )

    # -------------------------- Tick Loop ---------------------------------- #
    async def tick(self) -> None:
        """Process construction, upkeep, and production."""
        for b in self.buildings.values():
            if b.is_under_construction:
                done = b.tick()
                if done:
                    await self.db.execute(
                        "UPDATE player_buildings SET level = ?, is_under_construction = 0, ticks_remaining = 0 WHERE player_id = ? AND building_type = ?"
                        if self.db.cfg.driver == "sqlite" else
                        "UPDATE player_buildings SET level = $1, is_under_construction = 0, ticks_remaining = 0 WHERE player_id = $2 AND building_type = $3",
                        (b.level, self.player_id, b.template.name)
                    )
                    await self.logger.info("Building upgrade complete",
                                           player_id=self.player_id,
                                           building=b.template.name,
                                           new_level=b.level)
            else:
                # Apply upkeep → output
                upkeep = b.upkeep()
                output = b.outputs()
                try:
                    # Deduct upkeep if defined
                    if upkeep:
                        neg = {k: -v for k, v in upkeep.items()}
                        await self.resources.update_resources(self.player_id, neg)
                    # Add outputs
                    if output:
                        await self.resources.update_resources(self.player_id, output)
                except Exception as exc:
                    await self.logger.error("Building tick failed", player_id=self.player_id,
                                            building=b.template.name, error=str(exc))

    # -------------------------- Modifiers ---------------------------------- #
    def total_modifiers(self) -> Dict[str, float]:
        totals: Dict[str, float] = {}
        for b in self.buildings.values():
            for k, v in b.modifiers().items():
                totals[k] = totals.get(k, 0.0) + v
        return totals
