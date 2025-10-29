# utils/config.py
"""
Async YAML loader with atomic writes and a tiny in-memory cache.

Design:
- All disk IO goes through asyncio.to_thread to prevent blocking the loop.
- Cache invalidates when file mtime changes (observed on each read call).
- Writes are atomic: write to a temp file then os.replace().
- Keep the API extremely small and obvious.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import yaml


@dataclass
class _Cached:
    data: Dict[str, Any]
    mtime_ns: int


# Module-level cache keyed by absolute path.
_CACHE: Dict[Path, _Cached] = {}


async def _read_text(path: Path) -> str:
    return await asyncio.to_thread(path.read_text, encoding="utf-8")


async def _write_text_atomic(path: Path, content: str) -> None:
    def _write():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", delete=False, dir=path.parent, encoding="utf-8") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        os.replace(tmp_path, path)

    await asyncio.to_thread(_write)


async def load_yaml(path_str: str | Path) -> Dict[str, Any]:
    """
    Load a YAML file asynchronously with cache + mtime invalidation.
    Returns a fresh dict on each call (copy of cached structure) to avoid accidental mutation sharing.
    """
    path = Path(path_str).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    stat = await asyncio.to_thread(path.stat)
    mtime_ns = stat.st_mtime_ns

    cached = _CACHE.get(path)
    if cached and cached.mtime_ns == mtime_ns:
        # Return a shallow copy for safety; nested structures are the caller's responsibility.
        return dict(cached.data)

    text = await _read_text(path)
    data = yaml.safe_load(text) or {}
    _CACHE[path] = _Cached(data=data, mtime_ns=mtime_ns)
    return dict(data)


async def save_yaml(path_str: str | Path, data: Dict[str, Any]) -> None:
    """
    Atomically write YAML to disk and update cache coherently.
    """
    path = Path(path_str).resolve()
    dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    await _write_text_atomic(path, dumped)
    stat = await asyncio.to_thread(path.stat)
    _CACHE[path] = _Cached(data=dict(data), mtime_ns=stat.st_mtime_ns)


# Convenience accessors expected by the rest of the system.
APP_CONFIG_PATH = Path("./config/app.yaml")
LOGGER_CONFIG_PATH = Path("./config/logger.yaml")


async def get_app_config() -> Dict[str, Any]:
    return await load_yaml(APP_CONFIG_PATH)


async def get_logger_config() -> Dict[str, Any]:
    return await load_yaml(LOGGER_CONFIG_PATH)
