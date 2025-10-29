# routes/state.py
from __future__ import annotations

import json
from fastapi import APIRouter, Depends, Request, HTTPException

router = APIRouter()


async def _deps(request: Request):
    return request.app.state.db, request.app.state.logger, request.app.state.security


@router.get("/")
async def latest_state(request: Request, deps=Depends(_deps)):
    """
    Return the most recent world state snapshot payload (decrypted if world used no crypto, this is plain bytes->json).
    """
    db, logger, _sec = deps
    row = await db.fetch_one(
        "SELECT * FROM state_snapshots ORDER BY tick DESC LIMIT 1"
        if db.cfg.driver == "sqlite"
        else "SELECT * FROM state_snapshots ORDER BY tick DESC LIMIT 1"
    )
    if not row:
        raise HTTPException(status_code=404, detail="No snapshots available yet.")
    try:
        payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else json.loads(row["payload"].decode("utf-8"))
    except Exception as exc:
        await logger.error("Failed to parse snapshot payload", error=repr(exc))
        raise HTTPException(status_code=500, detail="Snapshot payload parse error.")
    return {"tick": row["tick"], "ts": row["ts"], "state": payload}
