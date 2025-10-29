# world.py
"""
Asynchronous world engine running a fixed-duration tick loop.

Responsibilities:
- Periodically read unprocessed commands.
- Apply them to in-memory state.
- Every N ticks, snapshot the state back to the database (single writer).
- Mark processed commands with processed=1, processed_ts, error if any.

This file is intentionally minimal yet production-shaped. Extend the reducer to grow your simulation.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Dict, Any, List

from utils.config import get_app_config, load_yaml
from utils.db import Database, DBConfig
from utils.logger import AsyncDBLogger
from game.economy.resources import ResourceManager
from game.auth.users import UserManager
from game.city.core import CityCore
from game.city.buildings import BuildingManager, BuildingTemplate, BUILDING_CONFIG_PATH


class CityState:
    """
    A tiny placeholder for the simulation state. Extend as needed.
    """

    def __init__(self) -> None:
        self.tick: int = 0
        self.population: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {"tick": self.tick, "population": self.population}


async def _apply_command(state: CityState, cmd: dict) -> None:
    """
    Transform state based on a command. Commands are simple and explicit.
    """
    ctype = cmd["type"]
    payload_raw = cmd["payload"]
    payload = json.loads(payload_raw) if isinstance(payload_raw, (bytes, bytearray)) else (
        json.loads(payload_raw) if isinstance(payload_raw, str) else payload_raw
    )

    if ctype == "increment_population":
        amount = int(payload.get("amount", 1))
        state.population += amount
    elif ctype == "decrement_population":
        amount = int(payload.get("amount", 1))
        state.population -= amount
    else:
        # Unknown commands are tolerated but marked as errors on the command row.
        raise ValueError(f"Unknown command type: {ctype}")


async def run_world_once(db: Database, logger: AsyncDBLogger, state: CityState, tick_rate_ms: int,
                         snapshot_interval: int) -> None:
    """
    Execute one tick:
    - fetch unprocessed commands
    - apply them
    - mark processed
    - optionally snapshot
    """
    start = time.time()

    # Load pending commands ordered by time, and by optional tick_target.
    cmds = await db.fetch_all(
        "SELECT * FROM commands WHERE processed = 0 ORDER BY COALESCE(tick_target, 9223372036854775807), ts ASC"
    )

    processed_ids: List[str] = []
    errors: Dict[str, str] = {}

    # Apply commands
    for cmd in cmds:
        try:
            await _apply_command(state, cmd)
            processed_ids.append(cmd["id"])
        except Exception as exc:
            errors[cmd["id"]] = repr(exc)

    # Commit processing state in a transaction
    async for txn in db.transaction():
        now = int(time.time() * 1000)
        for cid in processed_ids:
            await txn.execute(
                "UPDATE commands SET processed = 1, processed_ts = ?, error = NULL WHERE id = ?"
                if db.cfg.driver == "sqlite" else
                "UPDATE commands SET processed = 1, processed_ts = $1, error = NULL WHERE id = $2",
                (now, cid)
            )
        for cid, err in errors.items():
            await txn.execute(
                "UPDATE commands SET processed = 1, processed_ts = ?, error = ? WHERE id = ?"
                if db.cfg.driver == "sqlite" else
                "UPDATE commands SET processed = 1, processed_ts = $1, error = $2 WHERE id = $3",
                (now, err, cid)
            )

    # Advance tick and snapshot if due
    state.tick += 1
    if state.tick % snapshot_interval == 0:
        payload = json.dumps(state.to_dict()).encode("utf-8")
        await db.execute(
            "INSERT INTO state_snapshots (id, tick, ts, payload) VALUES (?, ?, ?, ?)"
            if db.cfg.driver == "sqlite" else
            "INSERT INTO state_snapshots (id, tick, ts, payload) VALUES ($1, $2, $3, $4)",
            (uuid.uuid4().hex, state.tick, int(time.time() * 1000), payload)
        )
        await logger.info("Snapshot stored", tick=state.tick, population=state.population)

    # Sleep the remainder of the tick
    elapsed = (time.time() - start) * 1000
    remain = max(0.0, (tick_rate_ms - elapsed) / 1000.0)
    await asyncio.sleep(remain)


async def main() -> None:
    """
    Launch the world loop based on config. This function is a controlled experiment:
    we measure, we observe, we adjust (via config).
    """
    cfg = await get_app_config()
    db_cfg = cfg.get("database", {})
    world_cfg = cfg.get("world", {})
    driver = str(db_cfg.get("driver", "sqlite"))
    path = db_cfg.get("path")
    dsn = db_cfg.get("dsn")

    tick_rate_ms = int(world_cfg.get("tick_rate_ms", 60_000))
    snapshot_interval = int(world_cfg.get("snapshot_interval", 5))

    db = Database(DBConfig(driver=driver, path=path, dsn=dsn))
    await db.connect()
    await db.init_schema()

    logger = AsyncDBLogger(db=db, source_name="world")
    await logger.start()
    await logger.info("World starting", tick_rate_ms=tick_rate_ms, snapshot_interval=snapshot_interval)

    # Load and initialize resource manager
    resource_manager = ResourceManager(db=db, logger=logger)
    await resource_manager.load_config()
    await logger.info("Resource manager initialized")

    # Load and initialize CityCores dynamically
    city_cores: dict[str, CityCore] = {}
    city_config_cache: dict = {}  # holds shared config for reuse
    await manage_city_cores(db, logger, resource_manager, city_cores, city_config_cache)
    await logger.info("Initial CityCore discovery complete", count=len(city_cores))

    # Initialize user manager (for registration/auth)
    user_manager = UserManager(db=db, logger=logger, resources=resource_manager)
    await logger.info("User manager initialized")

    state = CityState()

    try:
        while True:
            await run_world_once(db, logger, state, tick_rate_ms, snapshot_interval)
            # Maintain and tick all city cores
            await manage_city_cores(db, logger, resource_manager, city_cores, city_config_cache)
            await manage_buildings(db, logger, resource_manager, city_cores, {})  # cache dict outside loop if desired
            await manage_ai_agents(db, logger, city_cores, {}, state.tick)  # now with profile-aware logging

            for city in city_cores.values():
                await city.buildings.tick()
                await city.tick(state.tick)

    finally:
        await logger.info("World stopping")
        await logger.stop()
        await db.close()


# --------------------------------------------------------------------------- #
async def manage_city_cores(db: Database, logger: AsyncDBLogger, resource_manager: ResourceManager,
                            city_cores: dict, city_config_cache: dict) -> None:
    """
    Detects new or removed players, initializes CityCore instances for new ones,
    and ensures they are ready for ticking. Keeps the world loop clean.
    """
    players = await db.fetch_all("SELECT id FROM users")
    player_ids = {p["id"] for p in players}

    # Detect new players
    new_players = player_ids - set(city_cores.keys())
    for pid in new_players:
        city = CityCore(db=db, logger=logger, resource_manager=resource_manager, player_id=pid)

        # Load shared cached config once, reuse for new cores
        if not city_config_cache.get("config"):
            await city.load_config()
            city_config_cache["config"] = city.config
        else:
            city.config = dict(city_config_cache["config"])

        await city.load_state()
        city_cores[pid] = city
        await logger.info("City core created for new player", player_id=pid)

    # Optionally detect removed players (keep for logs)
    removed_players = set(city_cores.keys()) - player_ids
    for pid in removed_players:
        await logger.warn("Player removed, city core retained (manual cleanup recommended)", player_id=pid)


async def manage_buildings(db, logger, resource_manager, city_cores, building_config_cache):
    """
    Ensure each CityCore has its own BuildingManager and keep configs cached.
    Idempotent: safe to call every tick.
    """
    if not building_config_cache.get("config"):
        config = await load_yaml(BUILDING_CONFIG_PATH)
        building_config_cache["config"] = config
    else:
        config = dict(building_config_cache["config"])

    templates = {name: BuildingTemplate(name, data) for name, data in config["buildings"].items()}

    for pid, city in city_cores.items():
        if not hasattr(city, "buildings"):
            city.buildings = BuildingManager(db=db, logger=logger,
                                             resources=resource_manager,
                                             player_id=pid,
                                             templates=templates)
            await city.buildings.load_state()
            await logger.info("Building manager initialized", player_id=pid)


# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
async def manage_ai_agents(db, logger, city_cores, ai_config_cache, world_tick):
    """
    AI Agent management helper — now with telemetry summary.
    Idempotent, config-cached, and performance-friendly.
    """
    from game.ai.agents import AIAgent, AI_CONFIG_PATH, load_yaml

    # --- Config caching -------------------------------------------------- #
    if not ai_config_cache.get("config"):
        config = await load_yaml(AI_CONFIG_PATH)
        ai_config_cache["config"] = config
        ai_config_cache["agents"] = {}
        await logger.info(
            "AI configuration loaded and cached",
            profiles=list(config.get("profiles", {}).keys())
        )
    else:
        config = dict(ai_config_cache["config"])

    agents: dict[str, AIAgent] = ai_config_cache.get("agents", {})

    # --- Initialize missing agents -------------------------------------- #
    for pid, city in city_cores.items():
        if pid not in agents:
            agent = AIAgent(db=db, logger=logger, city_core=city, player_id=pid, config=config)
            agents[pid] = agent
            await logger.info(
                "AI agent initialized",
                player_id=pid,
                profile=agent.profile_name
            )

    # --- Tick each active agent ----------------------------------------- #
    for pid, agent in agents.items():
        try:
            await agent.think_and_act(world_tick)
        except Exception as exc:
            await logger.error(
                "AI agent tick failed",
                player_id=pid,
                profile=agent.profile_name,
                error=str(exc)
            )

    ai_config_cache["agents"] = agents

    # --- Telemetry Summary (every N ticks) ------------------------------- #
    telemetry_interval = int(config.get("telemetry_interval", 20))
    if world_tick % telemetry_interval == 0:
        summary = []
        for pid, agent in agents.items():
            status = "sleeping" if world_tick < agent.sleep_until else "awake"
            summary.append({
                "player_id": pid,
                "profile": agent.profile_name,
                "fatigue": round(agent.fatigue, 2),
                "status": status,
                "next_action_in": max(0, agent.sleep_until - world_tick)
            })
        await logger.info("AI telemetry snapshot", tick=world_tick, summary=summary)



if __name__ == "__main__":
    asyncio.run(main())
