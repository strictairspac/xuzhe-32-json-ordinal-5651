from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories import migrations as ledger
from src.repositories.migrations import list_migrations, queue_pending
from src.repositories.sources import purge_retirable_sources
from src.security.access import Actor, is_admin


router = APIRouter(prefix="/api/migrations", tags=["migration"])


@router.get("", dependencies=[Depends(is_admin)])
def index(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return {"items": list_migrations(limit, offset), "limit": limit, "offset": offset}


@router.post("/queue", status_code=202)
def queue_all(current: Actor = Depends(is_admin)):
    """把仍用旧存法且尚未建台账的批次排进迁移队列，重复调用不重复入库。"""
    return {"queued": len(queue_pending(current.email))}


@router.post("/{source_id}/retry", status_code=202)
def retry_one(source_id: str, current: Actor = Depends(is_admin)):
    """对账失败的批次人工重试；其他批次的搬运不受影响。"""
    row = ledger.retry_mismatch(source_id)
    if row is None:
        raise HTTPException(404, "Only a mismatched migration can be retried")
    return {"source_id": source_id, "status": "pending"}


@router.post("/purge", status_code=200)
def purge(current: Actor = Depends(is_admin)):
    """清理所有引用复核均已结束的旧底稿，返回被清理的底稿 ID。"""
    return {"purged": purge_retirable_sources(current.email)}
