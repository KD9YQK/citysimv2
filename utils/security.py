# utils/security.py
"""
Password and token auth with an optional debug bypass.

- Passwords: PBKDF2-HMAC-SHA256 with random 16-byte salt. Stored as:
  bytes: version(1) | salt(16) | iterations(4 big-endian) | digest(32)
- Tokens: 64 hex chars via secrets.token_hex(32). Stored on users.token.
- Debug bypass: if app config security.enabled is False, authenticate as a "debug" user auto-created.

All DB rows are accessed via row["col"].
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import struct
import time
import uuid
from typing import Optional, Tuple

from utils.config import get_app_config
from utils.db import Database


_ITERATIONS = 200_000
_VERSION = 1


def _pbkdf2(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)


def hash_password(password: str, iterations: int = _ITERATIONS) -> bytes:
    salt = os.urandom(16)
    digest = _pbkdf2(password, salt, iterations)
    return struct.pack(">B16sI32s", _VERSION, salt, iterations, digest)


def verify_password(password: str, blob: bytes) -> bool:
    try:
        version, salt, iterations, digest = struct.unpack(">B16sI32s", blob)
        if version != _VERSION:
            return False
    except Exception:
        return False
    candidate = _pbkdf2(password, salt, iterations)
    return hmac.compare_digest(candidate, digest)


def new_token() -> str:
    return secrets.token_hex(32)


class SecurityManager:
    def __init__(self, db: Database):
        self.db = db
        self._enabled: Optional[bool] = None
        self._token_header = "Authorization"
        self._token_prefix = "Bearer "

    async def refresh_config(self) -> None:
        cfg = await get_app_config()
        sec = cfg.get("security", {})
        self._enabled = bool(sec.get("enabled", True))
        self._token_header = str(sec.get("token_header", "Authorization"))
        self._token_prefix = str(sec.get("token_prefix", "Bearer "))

    async def ensure_bootstrap_debug_user(self) -> Optional[dict]:
        """
        Ensure a 'debug' user exists when security is disabled.
        """
        if self._enabled is None:
            await self.refresh_config()
        if self._enabled:
            return None
        u = await self.db.fetch_one("SELECT * FROM users WHERE username = ?" if self.db.cfg.driver == "sqlite"
                                    else "SELECT * FROM users WHERE username = $1", ("debug",))
        if u:
            return u
        now = int(time.time() * 1000)
        uid = uuid.uuid4().hex
        await self.db.execute(
            "INSERT INTO users (id, username, password_hash, token, created_at) VALUES (?, ?, ?, ?, ?)"
            if self.db.cfg.driver == "sqlite" else
            "INSERT INTO users (id, username, password_hash, token, created_at) VALUES ($1, $2, $3, $4, $5)",
            (uid, "debug", hash_password("debug"), new_token(), now)
        )
        return await self.db.fetch_one("SELECT * FROM users WHERE id = ?" if self.db.cfg.driver == "sqlite"
                                       else "SELECT * FROM users WHERE id = $1", (uid,))

    # ---- Public API --------------------------------------------------------

    async def authenticate_request(self, headers: dict) -> dict:
        """
        Validate request headers and return user row dict.
        - If security is disabled, return the debug user (auto-created).
        - If enabled, require a Bearer token that matches users.token.
        """
        if self._enabled is None:
            await self.refresh_config()

        if not self._enabled:
            user = await self.ensure_bootstrap_debug_user()
            if not user:
                raise RuntimeError("Debug user bootstrap failed.")
            return user

        header_name = self._token_header
        prefix = self._token_prefix

        auth_val = headers.get(header_name)
        if not auth_val or not isinstance(auth_val, str) or not auth_val.startswith(prefix):
            raise PermissionError("Missing or invalid auth header.")

        token = auth_val[len(prefix):].strip()
        if not token:
            raise PermissionError("Empty token.")

        user = await self.db.fetch_one(
            "SELECT * FROM users WHERE token = ?" if self.db.cfg.driver == "sqlite"
            else "SELECT * FROM users WHERE token = $1",
            (token,)
        )
        if not user:
            raise PermissionError("Invalid token.")
        return user

    async def create_user(self, username: str, password: str) -> dict:
        now = int(time.time() * 1000)
        uid = uuid.uuid4().hex
        pw = hash_password(password)
        tok = new_token()
        await self.db.execute(
            "INSERT INTO users (id, username, password_hash, token, created_at) VALUES (?, ?, ?, ?, ?)"
            if self.db.cfg.driver == "sqlite" else
            "INSERT INTO users (id, username, password_hash, token, created_at) VALUES ($1, $2, $3, $4, $5)",
            (uid, username, pw, tok, now)
        )
        row = await self.db.fetch_one(
            "SELECT * FROM users WHERE id = ?" if self.db.cfg.driver == "sqlite"
            else "SELECT * FROM users WHERE id = $1", (uid,)
        )
        return row

    async def rotate_token(self, user_id: str) -> str:
        tok = new_token()
        await self.db.execute(
            "UPDATE users SET token = ? WHERE id = ?" if self.db.cfg.driver == "sqlite"
            else "UPDATE users SET token = $1 WHERE id = $2",
            (tok, user_id)
        )
        return tok
