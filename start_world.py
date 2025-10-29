"""
Startup runner for the City Sim v2 world engine.

Loads configuration, connects to the database, and starts
the asynchronous tick loop defined in world.py.
"""

from __future__ import annotations

import asyncio
import sys
import signal

from utils.config import get_app_config
from utils.db import Database, DBConfig
from utils.logger import AsyncDBLogger
import world


async def _load_settings():
    cfg = await get_app_config()
    world_cfg = cfg.get("world", {})
    db_cfg = cfg.get("database", {})

    tick_rate_ms = int(world_cfg.get("tick_rate_ms", 60000))
    snapshot_interval = int(world_cfg.get("snapshot_interval", 5))
    driver = str(db_cfg.get("driver", "sqlite")).lower()
    path = db_cfg.get("path")
    dsn = db_cfg.get("dsn")

    print(f"[startup] World tick_rate_ms={tick_rate_ms} snapshot_interval={snapshot_interval}")
    print(f"[startup] Using database driver: {driver}")
    if driver == "sqlite":
        print(f"[startup] SQLite path: {path or './city.db'}")
    elif driver == "postgres":
        print(f"[startup] PostgreSQL DSN: {dsn or '(none)'}")
    else:
        print(f"[startup] Invalid database driver: {driver}")
        sys.exit(1)

    return cfg, tick_rate_ms, snapshot_interval


async def main() -> None:
    """
    Entry point for running the simulation loop.
    """
    cfg, tick_rate_ms, snapshot_interval = await _load_settings()
    db_cfg = cfg.get("database", {})
    driver = db_cfg.get("driver", "sqlite")
    path = db_cfg.get("path")
    dsn = db_cfg.get("dsn")

    # Initialise DB + logger
    db = Database(DBConfig(driver=driver, path=path, dsn=dsn))
    await db.connect()
    await db.init_schema()

    logger = AsyncDBLogger(db=db, source_name="world")
    await logger.start()
    await logger.info("World process started", driver=driver)

    # Trap Ctrl+C / SIGTERM for graceful shutdown
    stop_event = asyncio.Event()

    def _stop_signal(*_):
        print("\n[shutdown] Received stop signal.")
        stop_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop_signal)
        except NotImplementedError:
            # Windows doesn't implement signal handlers in asyncio
            pass

    # Start the main loop
    world_task = asyncio.create_task(
        world.main(), name="world-loop"
    )

    # Wait until stopped
    await stop_event.wait()
    world_task.cancel()

    try:
        await world_task
    except asyncio.CancelledError:
        pass

    await logger.info("World process shutting down")
    await logger.stop()
    await db.close()
    print("[shutdown] Clean exit complete.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[shutdown] Interrupted by user.")
