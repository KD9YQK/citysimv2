# routes/users.py
from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request

from game.auth.users import UserManager
from game.economy.resources import ResourceManager

router = APIRouter()


# Dependency loader: returns db, logger, and security
async def _deps(request: Request):
    return request.app.state.db, request.app.state.logger, request.app.state.security


# --------------------------------------------------------------------------- #
@router.post("/register")
async def register_user(request: Request, deps=Depends(_deps)) -> Dict[str, Any]:
    """
    Create a new user and initialize their resources.
    Body: {"username": "name", "password": "secret"}
    """
    db, logger, _security = deps
    body = await request.json()

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", "")).strip()

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password are required.")

    # Instantiate managers for this request
    resource_manager = ResourceManager(db=db, logger=logger)
    user_manager = UserManager(db=db, logger=logger, resources=resource_manager)

    try:
        user = await user_manager.register(username=username, password=password)
        return {
            "status": "ok",
            "user": {"id": user["id"], "username": user["username"]},
            "token": user["token"],
        }
    except Exception as exc:
        await logger.error("User registration failed", error=str(exc), username=username)
        raise HTTPException(status_code=500, detail=f"Registration error: {exc}")


# --------------------------------------------------------------------------- #
@router.post("/login")
async def login_user(request: Request, deps=Depends(_deps)) -> Dict[str, Any]:
    """
    Log in an existing user and obtain a new token.
    Body: {"username": "name", "password": "secret"}
    """
    db, logger, _security = deps
    body = await request.json()

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", "")).strip()

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password are required.")

    resource_manager = ResourceManager(db=db, logger=logger)
    user_manager = UserManager(db=db, logger=logger, resources=resource_manager)

    try:
        result = await user_manager.login(username=username, password=password)
        return {
            "status": "ok",
            "user": result["user"],
            "token": result["token"],
            "expires_at": result["expires_at"],
        }
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except Exception as exc:
        await logger.error("Login failed", error=str(exc), username=username)
        raise HTTPException(status_code=500, detail=f"Login error: {exc}")


# --------------------------------------------------------------------------- #
@router.get("/me")
async def get_me(request: Request, deps=Depends(_deps)) -> Dict[str, Any]:
    """
    Return information about the authenticated user.
    Requires valid Bearer token in Authorization header.
    """
    db, logger, security = deps

    try:
        user = await security.authenticate_request(dict(request.headers))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Auth error: {exc}")

    return {
        "id": user["id"],
        "username": user["username"],
        "created_at": user["created_at"],
        "token_created_at": user.get("token_created_at"),
        "now": int(time.time() * 1000),
    }
