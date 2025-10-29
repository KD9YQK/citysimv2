"""
Application startup script for City Sim v2.

Loads app configuration from config/app.yaml, ensures
the database and logger configs are valid, and starts
the FastAPI server using uvicorn.

This is the canonical way to run the API in both dev and prod.
"""

from __future__ import annotations

import asyncio
import sys

import uvicorn

from utils.config import get_app_config


async def _load_settings():
    cfg = await get_app_config()

    app_cfg = cfg.get("app", {})
    host = str(app_cfg.get("host", "0.0.0.0"))
    port = int(app_cfg.get("port", 8080))

    db_cfg = cfg.get("database", {})
    driver = str(db_cfg.get("driver", "sqlite")).lower()

    print(f"[startup] Using database driver: {driver}")
    if driver == "sqlite":
        print(f"[startup] SQLite path: {db_cfg.get('path', './city.db')}")
    elif driver == "postgres":
        print(f"[startup] PostgreSQL DSN: {db_cfg.get('dsn', '(none)')}")
    else:
        print(f"[startup] Invalid database driver: {driver}")
        sys.exit(1)

    sec_cfg = cfg.get("security", {})
    if not sec_cfg.get("enabled", True):
        print("[startup] Security is DISABLED — debug mode active.")
    else:
        print("[startup] Security enabled.")

    return host, port


async def main() -> None:
    """
    Entry point for launching the FastAPI app.
    """
    host, port = await _load_settings()

    # Import lazily after config load to avoid circular import noise
    from app import app

    print(f"[startup] Launching API on {host}:{port}")
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[shutdown] Interrupted by user.")
