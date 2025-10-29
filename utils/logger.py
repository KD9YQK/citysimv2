# utils/logger.py
"""
Async logger with a console sink and an optional DB sink.

- Console sink: JSON lines, immediate.
- DB sink: buffered queue, flushed every N ms, stored in `logs`.
- Config loaded via utils.config.get_logger_config().

Used both by API (source_name: "api") and world engine (override source_name: "world").
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Dict, Optional

from utils.config import get_logger_config
from utils.db import Database


_LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}


class AsyncDBLogger:
    def __init__(self, db: Database, source_name: Optional[str] = None):
        self.db = db
        self._cfg: Dict[str, Any] = {}
        self._level = _LEVELS["INFO"]
        self._db_enabled = True
        self._flush_ms = 2000
        self._format = "json"
        self._source = source_name or "api"

        self._queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
        self._flusher_task: Optional[asyncio.Task] = None
        self._stop_evt = asyncio.Event()

    async def start(self) -> None:
        self._cfg = await get_logger_config()
        self._level = _LEVELS.get(str(self._cfg.get("level", "INFO")).upper(), 20)
        self._db_enabled = bool(self._cfg.get("db_enabled", True))
        self._flush_ms = int(self._cfg.get("flush_interval_ms", 2000))
        self._format = str(self._cfg.get("format", "json"))
        src = self._cfg.get("source_name")
        if src:
            self._source = str(src)

        self._flusher_task = asyncio.create_task(self._flusher_loop())

    async def stop(self) -> None:
        self._stop_evt.set()
        if self._flusher_task:
            await self._flusher_task

    # ---- Logging API -------------------------------------------------------

    def _should(self, level: str) -> bool:
        return _LEVELS[level] >= self._level

    async def debug(self, msg: str, **ctx: Any) -> None:
        await self._emit("DEBUG", msg, ctx)

    async def info(self, msg: str, **ctx: Any) -> None:
        await self._emit("INFO", msg, ctx)

    async def warn(self, msg: str, **ctx: Any) -> None:
        await self._emit("WARN", msg, ctx)

    async def error(self, msg: str, **ctx: Any) -> None:
        await self._emit("ERROR", msg, ctx)

    async def _emit(self, level: str, msg: str, ctx: Dict[str, Any]) -> None:
        if not self._should(level):
            return

        entry = {
            "ts": int(time.time() * 1000),
            "level": level,
            "source": self._source,
            "message": msg,
            "context": ctx or None,
        }

        # Console sink
        print(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))

        # DB sink
        if self._db_enabled:
            await self._queue.put(entry)

    # ---- Flusher -----------------------------------------------------------

    async def _flusher_loop(self) -> None:
        """
        Periodically flush queued logs to the database.
        """
        interval = max(50, self._flush_ms)

        while not self._stop_evt.is_set():
            await asyncio.sleep(interval / 1000)
            await self._flush_once()

        # Final drain
        await self._flush_once()

    async def _flush_once(self) -> None:
        batch = []
        try:
            while True:
                batch.append(self._queue.get_nowait())
        except asyncio.QueueEmpty:
            pass

        if not batch:
            return

        rows = []
        for e in batch:
            rows.append((
                uuid.uuid4().hex,
                int(e["ts"]),
                str(e["level"]),
                str(e["source"]),
                str(e["message"]),
                json.dumps(e["context"]) if e.get("context") is not None else None,
            ))

        try:
            await self.db.executemany(
                "INSERT INTO logs (id, ts, level, source, message, context) VALUES (?, ?, ?, ?, ?, ?)"
                if self.db.cfg.driver == "sqlite" else
                "INSERT INTO logs (id, ts, level, source, message, context) VALUES ($1, $2, $3, $4, $5, $6)",
                rows
            )
        except Exception as exc:
            # Surface the error loudly; this is not allowed to fail silently.
            print(json.dumps({
                "ts": int(time.time() * 1000),
                "level": "ERROR",
                "source": f"{self._source}.logger",
                "message": "Failed to flush logs to database",
                "context": {"error": repr(exc), "batch_size": len(batch)}
            }, ensure_ascii=False))
            raise
