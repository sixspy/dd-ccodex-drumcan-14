"""总线负载板与甲路径的拒写痕迹。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from drumcan.routers.deps import open_operator
from drumcan.services.load_svc import load_board
from drumcan.services.reject_svc import list_rejects

router = APIRouter(prefix="/api/loadboard", tags=["load"])


@router.get("")
def board(window_ms: int | None = None, ctx=Depends(open_operator)):
    return load_board(ctx["conn"], window_ms)


@router.get("/rejects")
def rejects(channel: str | None = None, ctx=Depends(open_operator)):
    return list_rejects(ctx["conn"], channel or None)
