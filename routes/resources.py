# routes/resources.py
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from game.economy.resources import ResourceManager

router = APIRouter()


async def _deps(request: Request):
    return request.app.state.db, request.app.state.logger, request.app.state.security


# --------------------------------------------------------------------------- #
@router.get("/")
async def get_my_resources(request: Request, deps=Depends(_deps)):
    """
    Return the authenticated player's current resource balances.
    Requires a valid Bearer token in Authorization header.
    """
    db, logger, security = deps

    # Authenticate
    try:
        user = await security.authenticate_request(dict(request.headers))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Auth error: {exc}")

    # Initialize resource manager on demand
    resource_manager = ResourceManager(db=db, logger=logger)
    await resource_manager.load_config()

    try:
        # Ensure player's resource rows exist and sync with config
        await resource_manager.sync_player_resources(user["id"])
        balances = await resource_manager.get_resources(user["id"])
    except Exception as exc:
        await logger.error("Failed to fetch player resources", user_id=user["id"], error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to fetch resources")

    return {
        "player_id": user["id"],
        "resources": balances,
    }
