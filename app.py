# app.py
"""
FastAPI entrypoint that wires together config, database, logger, and security.
"""

from __future__ import annotations

import asyncio
from typing import Callable, Awaitable

from fastapi import FastAPI

from utils.config import get_app_config
from utils.db import Database, DBConfig
from utils.logger import AsyncDBLogger
from utils.security import SecurityManager


def create_app() -> FastAPI:
    app = FastAPI(title="City Sim v2 API", version="1.0")

    @app.on_event("startup")
    async def _startup() -> None:
        cfg = await get_app_config()

        # Database
        db_cfg = cfg.get("database", {})
        driver = str(db_cfg.get("driver", "sqlite")).lower()
        path = db_cfg.get("path")
        dsn = db_cfg.get("dsn")
        db = Database(DBConfig(driver=driver, path=path, dsn=dsn))
        await db.connect()
        await db.init_schema()

        # Logger
        logger = AsyncDBLogger(db=db, source_name="api")
        await logger.start()
        await logger.info("API startup complete", driver=driver)

        # Security
        security = SecurityManager(db=db)
        await security.refresh_config()
        await security.ensure_bootstrap_debug_user()

        # Stash in app state
        app.state.db = db
        app.state.logger = logger
        app.state.security = security
        app.state.app_config = cfg

        # Include routes after dependencies exist
        from routes import health, state, commands, users, resources
        app.include_router(health.router, prefix="/health", tags=["health"])
        app.include_router(state.router, prefix="/state", tags=["state"])
        app.include_router(commands.router, prefix="/commands", tags=["commands"])
        app.include_router(users.router, prefix="/users", tags=["users"])
        app.include_router(resources.router, prefix="/resources", tags=["resources"])

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        logger: AsyncDBLogger = app.state.logger
        db: Database = app.state.db
        await logger.info("API shutting down")
        await logger.stop()
        await db.close()

    return app


# Uvicorn entry
app = create_app()
