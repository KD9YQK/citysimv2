# routes/commands.py
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

router = APIRouter()


async def _deps(request: Request):
    return request.app.state.db, request.app.state.logger, request.app.state.security


@router.post("/")
async def enqueue_command(request: Request, deps=Depends(_deps)):
    """
    Authenticated command intake.
    Body schema:
      {
        "type": "increment_population",
        "payload": {...},      # JSON object
        "tick_target": 1234    # optional
      }
    """
    db, logger, security = deps
    # Auth
    try:
        user = await security.authenticate_request(dict(request.headers))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Auth error: {exc}")

    body = await request.json()
    cmd_type = body.get("type")
    payload = body.get("payload")
    tick_target = body.get("tick_target")

    if not isinstance(cmd_type, str) or not cmd_type:
        raise HTTPException(status_code=400, detail="Command type required.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be an object.")
    if tick_target is not None and not isinstance(tick_target, int):
        raise HTTPException(status_code=400, detail="tick_target must be integer if provided.")

    now = int(time.time() * 1000)
    cmd_id = uuid.uuid4().hex
    payload_bytes = json.dumps(payload).encode("utf-8")

    await db.execute(
        "INSERT INTO commands (id, ts, actor, type, payload, tick_target, processed) VALUES (?, ?, ?, ?, ?, ?, ?)"
        if db.cfg.driver == "sqlite" else
        "INSERT INTO commands (id, ts, actor, type, payload, tick_target, processed) VALUES ($1, $2, $3, $4, $5, $6, $7)",
        (cmd_id, now, user["username"], cmd_type, payload_bytes, tick_target, 0)
    )
    await logger.info("Command enqueued", id=cmd_id, type=cmd_type, actor=user["username"])

    return {"id": cmd_id, "status": "queued"}


@router.get("/")
async def list_commands(request: Request, deps=Depends(_deps), limit: int = 50):
    """
    List the most recent commands (for debugging/inspection).
    """
    db, _logger, security = deps
    try:
        await security.authenticate_request(dict(request.headers))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    limit = max(1, min(200, int(limit)))
    rows = await db.fetch_all(
        f"SELECT id, ts, actor, type, processed, error FROM commands ORDER BY ts DESC LIMIT {limit}"
    )
    return {"items": rows}
