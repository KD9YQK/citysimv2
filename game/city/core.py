# game/city/core.py
"""
CityCore — the governing metabolism of a city.

Responsibilities:
- Consume food each tick
- Adjust population growth or decline
- Apply base caps (housing limit)
- Collect taxes and pay upkeep
- Update player resources and persist state
- Log key events (growth, starvation, collapse, finances)

Configuration: ./config/city.yaml
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, Any

from utils.config import load_yaml
from utils.db import Database
from utils.logger import AsyncDBLogger
from game.economy.resources import ResourceManager
from game.city.buildings import BuildingManager

CITY_CONFIG_PATH = Path("./config/city.yaml")


class CityCore:
    def __init__(self, db: Database, logger: AsyncDBLogger, resource_manager: ResourceManager, player_id: str):
        self.db = db
        self.logger = logger
        self.resources = resource_manager
        self.player_id = player_id
        # Managers
        self.buildings: BuildingManager | None = None

        # Configuration
        self.config: Dict[str, Any] = {}

        # State
        self.population: int = 0
        self.base_cap: int = 0
        self.tax_rate: float = 0.0
        self.food_consumption: float = 1.0
        self.growth_rate: float = 0.01
        self.upkeep_cost: int = 0
        self.productivity: float = 1.0
        self.defense: int = 0
        self.happiness: float = 0.0
        self.tick_count: int = 0

    # ------------------------------------------------------------------ #
    async def load_config(self) -> None:
        """Load static city configuration from YAML."""
        self.config = await load_yaml(CITY_CONFIG_PATH)
        self.food_consumption = float(self.config.get("food_consumption_per_citizen", 1.0))
        self.growth_rate = float(self.config.get("base_growth_rate", 0.01))
        self.tax_rate = float(self.config.get("base_tax_rate", 0.05))
        self.base_cap = int(self.config.get("base_population_cap", 200))
        self.upkeep_cost = int(self.config.get("base_upkeep_cost", 0))
        self.productivity = float(self.config.get("productivity_modifier", 1.0))
        await self.logger.info("City config loaded", player_id=self.player_id)

    # ------------------------------------------------------------------ #
    async def load_state(self) -> None:
        """Load city state from DB or initialize new."""
        row = await self.db.fetch_one(
            "SELECT * FROM city_state WHERE player_id = ?" if self.db.cfg.driver == "sqlite"
            else "SELECT * FROM city_state WHERE player_id = $1",
            (self.player_id,),
        )

        if row:
            self.population = int(row["population"])
            self.base_cap = int(row["base_cap"])
            self.tax_rate = float(row["tax_rate"])
        else:
            self.population = int(self.config.get("starting_population", 100))
            await self.db.execute(
                "INSERT INTO city_state (player_id, population, base_cap, tax_rate) VALUES (?, ?, ?, ?)"
                if self.db.cfg.driver == "sqlite" else
                "INSERT INTO city_state (player_id, population, base_cap, tax_rate) VALUES ($1, $2, $3, $4)",
                (self.player_id, self.population, self.base_cap, self.tax_rate),
            )
            await self.resources.sync_player_resources(self.player_id)
            await self.logger.info(
                "Initialized new city state", player_id=self.player_id, population=self.population
            )
        # Initialize building manager
        from game.city.buildings import BuildingTemplate, BUILDING_CONFIG_PATH
        from utils.config import load_yaml
        config = await load_yaml(BUILDING_CONFIG_PATH)
        templates = {name: BuildingTemplate(name, data) for name, data in config["buildings"].items()}
        self.buildings = BuildingManager(self.db, self.logger, self.resources, self.player_id, templates)
        await self.buildings.load_state()
        await self.logger.info("Building manager attached", player_id=self.player_id)

    # ------------------------------------------------------------------ #
    async def tick(self, world_tick: int | None = None) -> None:
        """Advance one simulation tick."""
        start = time.time()
        self.tick_count = world_tick or getattr(self, "tick_count", 0) + 1
        try:
            # --- Tick buildings first ---
            if self.buildings:
                await self.buildings.tick()
                modifiers = self.buildings.total_modifiers()
            else:
                modifiers = {}

            # --- Apply building modifiers ---
            pop_bonus = int(modifiers.get("population_cap", 0))
            defense_bonus = int(modifiers.get("defense", 0))
            happiness_bonus = float(modifiers.get("happiness", 0))
            productivity_bonus = float(modifiers.get("productivity", 0))

            # Adjust city stats dynamically
            self.base_cap = int(self.config.get("base_population_cap", 200)) + pop_bonus
            self.productivity = float(self.config.get("productivity_modifier", 1.0)) + productivity_bonus
            self.defense = defense_bonus
            self.happiness = happiness_bonus

            resources = await self.resources.get_resources(self.player_id)
            food = resources.get("food", 0)
            gold = resources.get("gold", 0)

            required_food = int(self.population * self.food_consumption)
            food_delta = -required_food
            growth_factor = 1.0

            # --- Food and happiness influence ---
            if food >= required_food:
                growth_factor += self.growth_rate + (self.happiness * 0.0005)
            else:
                deficit_ratio = (required_food - food) / required_food if required_food > 0 else 0
                growth_factor -= min(0.5, deficit_ratio)
                food_delta = -food
                await self.logger.warn("Food shortage", player_id=self.player_id, deficit=required_food - food)

            # --- Apply growth and cap ---
            new_population = int(self.population * growth_factor)
            if new_population > self.base_cap:
                new_population = self.base_cap
            if new_population < 0:
                new_population = 0

            # --- Taxation and upkeep ---
            tax_income = int(new_population * self.tax_rate * self.productivity)
            gold_delta = tax_income - self.upkeep_cost

            if gold + gold_delta < 0:
                gold_delta = -gold

            await self.resources.update_resources(
                self.player_id, {"food": food_delta, "gold": gold_delta}
            )

            await self.db.execute(
                "UPDATE city_state SET population = ?, base_cap = ?, tax_rate = ? WHERE player_id = ?"
                if self.db.cfg.driver == "sqlite" else
                "UPDATE city_state SET population = $1, base_cap = $2, tax_rate = $3 WHERE player_id = $4",
                (new_population, self.base_cap, self.tax_rate, self.player_id),
            )

            await self.logger.info(
                "City tick complete",
                player_id=self.player_id,
                old_population=self.population,
                new_population=new_population,
                food_change=food_delta,
                gold_change=gold_delta,
                tax_income=tax_income,
                upkeep=self.upkeep_cost,
                productivity=self.productivity,
                modifiers=modifiers,
            )

            if new_population == 0 and self.population > 0:
                await self.logger.warn("City collapse", player_id=self.player_id)

            self.population = new_population

            # --- City summary snapshot ---
            summary = {
                "population": self.population,
                "cap": self.base_cap,
                "defense": getattr(self, "defense", 0),
                "happiness": round(getattr(self, "happiness", 0.0), 2),
                "productivity": round(self.productivity, 2),
                "tax_rate": round(self.tax_rate, 3),
            }
            await self.logger.debug(
                "City summary",
                player_id=self.player_id,
                summary=summary
            )

            import uuid
            snapshot_id = uuid.uuid4().hex
            now_ms = int(time.time() * 1000)
            await self.db.execute(
                "INSERT INTO city_snapshots (id, player_id, ts, tick, population, cap, defense, happiness, productivity, tax_rate) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                if self.db.cfg.driver == "sqlite" else
                "INSERT INTO city_snapshots (id, player_id, ts, tick, population, cap, defense, happiness, productivity, tax_rate) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
                (
                    snapshot_id,
                    self.player_id,
                    now_ms,
                    getattr(self, "tick_count", 0),  # optional, or pass world tick if available
                    self.population,
                    self.base_cap,
                    getattr(self, "defense", 0),
                    getattr(self, "happiness", 0.0),
                    self.productivity,
                    self.tax_rate,
                ),
            )


        except Exception as exc:
            await self.logger.error("City tick error", player_id=self.player_id, error=str(exc))
        finally:
            elapsed = (time.time() - start) * 1000
            await self.logger.debug("City tick elapsed", ms=round(elapsed, 2))
