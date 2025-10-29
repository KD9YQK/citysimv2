# game/auth/users.py
"""
User management service:
- Registration and login
- Token expiry (7 days)
- Integrates with ResourceManager for new player setup
"""

from __future__ import annotations
import time
import uuid
from typing import Optional, Dict, Any

from utils.security import (
    SecurityManager,
    verify_password,
    hash_password,
    new_token,
)
from utils.db import Database
from utils.logger import AsyncDBLogger
from game.economy.resources import ResourceManager


TOKEN_LIFESPAN_MS = 7 * 24 * 60 * 60 * 1000  # 7 days in milliseconds


class UserManager:
    def __init__(self, db: Database, logger: AsyncDBLogger, resources: ResourceManager):
        self.db = db
        self.logger = logger
        self.resources = resources
        self.security = SecurityManager(db)

    # ------------------------------------------------------------------ #
    async def register(self, username: str, password: str) -> Dict[str, Any]:
        """
        Create a new user and initialize their resources.
        Returns user dict (without password hash).
        """
        now = int(time.time() * 1000)
        uid = uuid.uuid4().hex
        pw_hash = hash_password(password)
        token = new_token()

        await self.db.execute(
            "INSERT INTO users (id, username, password_hash, token, token_created_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)"
            if self.db.cfg.driver == "sqlite" else
            "INSERT INTO users (id, username, password_hash, token, token_created_at, created_at) "
            "VALUES ($1, $2, $3, $4, $5, $6)",
            (uid, username, pw_hash, token, now, now),
        )

        await self.resources.sync_player_resources(uid)
        await self.logger.info("New user registered", username=username)

        user = await self.db.fetch_one(
            "SELECT id, username, token, token_created_at, created_at FROM users WHERE id = ?"
            if self.db.cfg.driver == "sqlite" else
            "SELECT id, username, token, token_created_at, created_at FROM users WHERE id = $1",
            (uid,),
        )
        return user

    # ------------------------------------------------------------------ #
    async def login(self, username: str, password: str) -> Dict[str, Any]:
        """
        Authenticate a user, rotate token, and update token_created_at.
        Returns {token, expires_at, user_info}.
        """
        user = await self.db.fetch_one(
            "SELECT * FROM users WHERE username = ?" if self.db.cfg.driver == "sqlite"
            else "SELECT * FROM users WHERE username = $1",
            (username,),
        )
        if not user:
            raise PermissionError("Invalid username or password.")

        if not verify_password(password, user["password_hash"]):
            raise PermissionError("Invalid username or password.")

        new_tok = new_token()
        now = int(time.time() * 1000)
        await self.db.execute(
            "UPDATE users SET token = ?, token_created_at = ? WHERE id = ?"
            if self.db.cfg.driver == "sqlite" else
            "UPDATE users SET token = $1, token_created_at = $2 WHERE id = $3",
            (new_tok, now, user["id"]),
        )

        expires = now + TOKEN_LIFESPAN_MS
        await self.logger.info("User login", username=username)

        return {
            "user": {"id": user["id"], "username": user["username"]},
            "token": new_tok,
            "expires_at": expires,
        }

    # ------------------------------------------------------------------ #
    async def verify_token(self, token: str) -> Optional[dict]:
        """
        Return user dict if valid and not expired; otherwise None.
        """
        user = await self.db.fetch_one(
            "SELECT * FROM users WHERE token = ?" if self.db.cfg.driver == "sqlite"
            else "SELECT * FROM users WHERE token = $1",
            (token,),
        )
        if not user:
            return None

        created = user.get("token_created_at")
        if not created:
            return None

        if int(time.time() * 1000) - created > TOKEN_LIFESPAN_MS:
            await self.logger.warn("Expired token", user_id=user["id"])
            return None

        return user
