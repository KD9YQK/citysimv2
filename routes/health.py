# routes/health.py
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


@router.get("/")
async def health():
    """
    Minimal health endpoint. No auth required.
    """
    # These fields are intentionally simple: stable strings and config summary.
    return {"status": "ok"}
