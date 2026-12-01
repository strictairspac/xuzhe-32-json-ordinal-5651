from sqlalchemy import and_, or_, select

from src.constants import LEASE_MS, MAX_ATTEMPTS, MigrationState
from src.database import engine
from src.encoding import new_id, now_ms
from src.models import migration_ledger
from src.repositories.audit import record
from src.repositories.sources import legacy_batches_needing_migration


public = [column for column in migration_ledger.c]


def queue_pending(actor: str) -> list[dict]:
    """把尚未建台账的旧存法批次登记为待迁移。已存在台账的批次不会重复排队。"""
    queued: list[dict] = []
    candidates = legacy_batches_needing_migration()
    with engine.begin() as connection:
        for candidate in candidates:
            now = now_ms()
            row = {
                "source_id": candidate["source_id"], "input_id": candidate["id"],
                "status": MigrationState.PENDING, "attempts": 0, "claim": None,
                "lease_at_ms": None, "lintel_count": None, "glyph_count": None,
                "attempt_count": None, "mismatch_detail": None, "last_error": None,
                "created_at_ms": now, "updated_at_ms": now,
            }
            connection.execute(migration_ledger.insert().values(**row))
            record(connection, actor, "migration.queued", candidate["id"])
            queued.append(row)
    return queued


def claim_next():
    """认领一个可执行的迁移任务。

    pending 直接认领；租约过期的 running 可被重新认领（中断重试）。
    对账失败(mismatch)与终态失败(failed)不会被自动认领，避免阻塞其他批次。
    """
    with engine.begin() as connection:
        now = now_ms()
        claimable = or_(
            migration_ledger.c.status == MigrationState.PENDING,
            and_(migration_ledger.c.status == MigrationState.RUNNING,
                 migration_ledger.c.lease_at_ms <= now),
        )
        query = select(migration_ledger).where(claimable).order_by(
            migration_ledger.c.created_at_ms, migration_ledger.c.source_id,
            migration_ledger.c.updated_at_ms,
        )
        row = connection.execute(
            query.limit(1).with_for_update(skip_locked=True)
        ).mappings().first()
        if row is None:
            return None
        if row["attempts"] >= MAX_ATTEMPTS:
            connection.execute(migration_ledger.update().where(
                migration_ledger.c.source_id == row["source_id"]
            ).values(
                status=MigrationState.FAILED, claim=None, lease_at_ms=None,
                last_error="Migration lease expired repeatedly", updated_at_ms=now,
            ))
            record(connection, "system", "migration.failed", row["input_id"])
            return None
        claim = new_id()
        connection.execute(migration_ledger.update().where(
            migration_ledger.c.source_id == row["source_id"]
        ).values(
            status=MigrationState.RUNNING, attempts=row["attempts"] + 1,
            claim=claim, lease_at_ms=now + LEASE_MS, updated_at_ms=now,
        ))
        return row["source_id"], claim, row["input_id"], row["attempts"] + 1


def mark_failed(source_id: str, claim: str, error: str) -> bool:
    """技术错误释放认领，允许后续重试；超过重试上限后由 claim_next 转 failed。"""
    with engine.begin() as connection:
        result = connection.execute(migration_ledger.update().where(
            migration_ledger.c.source_id == source_id,
            migration_ledger.c.claim == claim,
            migration_ledger.c.status == MigrationState.RUNNING,
        ).values(
            status=MigrationState.PENDING, claim=None, lease_at_ms=None,
            last_error=error[:2000], updated_at_ms=now_ms(),
        ))
        return result.rowcount == 1


def retry_mismatch(source_id: str) -> dict | None:
    """人工重试对账失败的批次（例如修正底稿后），其余批次不受影响。"""
    with engine.begin() as connection:
        row = connection.execute(select(migration_ledger).where(
            migration_ledger.c.source_id == source_id
        )).mappings().first()
        if row is None or row["status"] != MigrationState.MISMATCH:
            return None
        connection.execute(migration_ledger.update().where(
            migration_ledger.c.source_id == source_id
        ).values(
            status=MigrationState.PENDING, claim=None, lease_at_ms=None,
            mismatch_detail=None, attempts=0, updated_at_ms=now_ms(),
        ))
        return dict(row)


def list_migrations(limit: int, offset: int) -> list[dict]:
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            select(*public).order_by(migration_ledger.c.created_at_ms,
                                     migration_ledger.c.source_id)
            .limit(limit).offset(offset)
        ).mappings()]
