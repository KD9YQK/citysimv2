# game/economy/resources.py
"""
Asynchronous resource management system.
- Loads configuration from config/resources.yaml
- Syncs player resource rows dynamically with config
- Supports atomic multi-resource updates
- Emits structured logs when auto-creating or modifying entries
"""

from __future__ import annotations
from pathlib import Path
from typing import Dict

from utils.config import load_yaml
from utils.db import Database
from utils.logger import AsyncDBLogger


RESOURCE_CONFIG_PATH = Path("./config/resources.yaml")


class ResourceManager:
    def __init__(self, db: Database, logger: AsyncDBLogger):
        self.db = db
        self.logger = logger
        self.resources: Dict[str, Dict[str, int]] = {}

    async def load_config(self) -> None:
        """
        Load resource configuration from YAML.
        """
        data = await load_yaml(RESOURCE_CONFIG_PATH)
        if not isinstance(data, dict):
            raise ValueError("resources.yaml must define a top-level mapping of resource definitions.")
        self.resources = data
        await self.logger.info("Resources config loaded", count=len(self.resources))

    async def sync_player_resources(self, player_id: str) -> None:
        """
        Ensure a player's resource entries match the config, inserting missing ones as needed.
        """
        rows = await self.db.fetch_all(
            "SELECT resource_name FROM player_resources WHERE player_id = ?"
            if self.db.cfg.driver == "sqlite" else
            "SELECT resource_name FROM player_resources WHERE player_id = $1",
            (player_id,),
        )
        existing = {r["resource_name"] for r in rows}
        new_resources = []
        for name, meta in self.resources.items():
            if name not in existing:
                amount = int(meta.get("starting_amount", 0))
                new_resources.append((player_id, name, amount))

        if new_resources:
            await self.db.executemany(
                "INSERT INTO player_resources (player_id, resource_name, amount) VALUES (?, ?, ?)"
                if self.db.cfg.driver == "sqlite" else
                "INSERT INTO player_resources (player_id, resource_name, amount) VALUES ($1, $2, $3)",
                new_resources,
            )
            await self.logger.info(
                "Player resources synced",
                player_id=player_id,
                added=[r[1] for r in new_resources],
            )

    async def get_resources(self, player_id: str) -> Dict[str, int]:
        rows = await self.db.fetch_all(
            "SELECT resource_name, amount FROM player_resources WHERE player_id = ?"
            if self.db.cfg.driver == "sqlite" else
            "SELECT resource_name, amount FROM player_resources WHERE player_id = $1",
            (player_id,),
        )
        return {r["resource_name"]: r["amount"] for r in rows}

    async def update_resources(self, player_id: str, deltas: Dict[str, float]) -> None:
        """
        Apply multiple resource deltas atomically.
        Example: {"wood": -10, "stone": -5, "gold": +20}
        """
        invalid = [r for r in deltas.keys() if r not in self.resources]
        if invalid:
            raise ValueError(f"Unknown resources: {invalid}")

        async for txn in self.db.transaction():
            for name, delta in deltas.items():
                await txn.execute(
                    "UPDATE player_resources SET amount = amount + ? WHERE player_id = ? AND resource_name = ?"
                    if self.db.cfg.driver == "sqlite" else
                    "UPDATE player_resources SET amount = amount + $1 WHERE player_id = $2 AND resource_name = $3",
                    (delta, player_id, name),
                )
        await self.logger.info("Resources updated", player_id=player_id, deltas=deltas)
