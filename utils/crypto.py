# utils/crypto.py
"""
Thin Fernet helper for optional encryption.

Key management:
- Key path provided explicitly to load/save.
- You can store it under ./config/fernet.key for dev convenience.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet


async def _read_bytes(path: Path) -> bytes:
    return await asyncio.to_thread(path.read_bytes)


async def _write_bytes(path: Path, data: bytes) -> None:
    def _w():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    await asyncio.to_thread(_w)


async def generate_key() -> bytes:
    return Fernet.generate_key()


async def save_key(path: str | Path, key: bytes) -> None:
    await _write_bytes(Path(path), key)


async def load_key(path: str | Path) -> Optional[bytes]:
    p = Path(path)
    if not p.exists():
        return None
    return await _read_bytes(p)


class FernetBox:
    def __init__(self, key: Optional[bytes]):
        self._fernet = Fernet(key) if key else None

    def encrypt(self, data: bytes) -> bytes:
        if not self._fernet:
            return data
        return self._fernet.encrypt(data)

    def decrypt(self, data: bytes) -> bytes:
        if not self._fernet:
            return data
        # Bubble errors; caller must handle.
        return self._fernet.decrypt(data)
