"""逐批迁移编排：对账 → 整批切换 → 失败隔离 → 中断重试。

关键约束：
- 迁移期间刻工照常录入（新批次走新存法，互不干扰）；
- 同一批次的关系行按自然键幂等写入，中断重试不重复入库；
- 对账（字格、试刻、空位，含零刻深/未测区分）逐行比对，任何一笔对不上，
  该批次留在旧存法照旧出交版清单，其他批次继续迁移；
- 对账通过后，新底稿、关系行、批次存法在同一事务内整批切换；
- 已排队的复核绑定旧底稿，切换不影响它们（见 repositories.runs）。
"""

import logging

from sqlalchemy import select

from src.constants import MigrationState, Storage
from src.database import engine
from src.domain.inputs import Payload
from src.domain.relational import expand_relational, reconcile
from src.encoding import new_id, now_ms
from src.models import audits, inputs, metadata, migration_ledger, sources
from src.repositories import migrations as ledger
from src.repositories.sources import (
    copy_relational_rows, create_source, mark_retirable_if_idle,
)


logger = logging.getLogger(__name__)


def run_next_migration() -> bool:
    """认领并执行一个迁移任务，返回是否处理了任务。"""
    claimed = ledger.claim_next()
    if claimed is None:
        return False
    legacy_source_id, claim, input_id, _attempt = claimed
    try:
        _migrate_one(legacy_source_id, claim, input_id)
    except Exception:
        logger.exception("Migration failed for batch %s", input_id)
        ledger.mark_failed(legacy_source_id, claim, "Migration failed. See worker logs.")
    return True


def _migrate_one(legacy_source_id: str, claim: str, input_id: str) -> None:
    with engine.begin() as connection:
        # 行锁串行化同一批次的迁移，并发 worker 下也只会有一个执行者
        locked = connection.execute(
            select(migration_ledger).where(
                migration_ledger.c.source_id == legacy_source_id
            ).with_for_update(skip_locked=True)
        ).mappings().first()
        if locked is None or locked["claim"] != claim:
            return

        legacy_source = connection.execute(select(sources).where(
            sources.c.id == legacy_source_id
        )).mappings().first()
        if legacy_source is None or legacy_source["legacy_payload"] is None:
            raise RuntimeError("Legacy draft is missing or already purged")
        payload = Payload.model_validate(legacy_source["legacy_payload"])

        # 重试时复用同一关系化底稿；自然键幂等保证重复执行不产生重复行
        new_source = connection.execute(select(sources).where(
            sources.c.input_id == input_id,
            sources.c.storage == Storage.RELATIONAL,
        ).order_by(sources.c.created_at_ms.desc())).mappings().first()
        if new_source is None:
            new_source_id = create_source(
                connection, input_id, Storage.RELATIONAL, None,
                min_depth_um=payload.min_depth_um,
            )
        else:
            new_source_id = new_source["id"]

        counts = copy_relational_rows(connection, new_source_id, payload)

        lintels = _fetch(connection, "relational_lintels", new_source_id)
        glyphs = _fetch(connection, "relational_glyphs", new_source_id)
        attempts = _fetch(connection, "relational_attempts", new_source_id)
        ok, problems = reconcile(payload, expand_relational(lintels, glyphs, attempts))

        if not ok:
            # 一笔对不上：整批留在旧存法，台账记录差异，交版清单仍按旧底稿出
            connection.execute(migration_ledger.update().where(
                migration_ledger.c.source_id == legacy_source_id
            ).values(
                status=MigrationState.MISMATCH, claim=None, lease_at_ms=None,
                mismatch_detail="；".join(problems)[:2000], updated_at_ms=now_ms(),
            ))
            connection.execute(audits.insert().values(
                id=new_id(), actor="system", action="migration.mismatch",
                subject=input_id, created_at_ms=now_ms(),
            ))
            return

        # 对账无误：同事务整批切换读取来源，旧 JSON 底稿保留但不再被读取
        connection.execute(inputs.update().where(inputs.c.id == input_id).values(
            storage=Storage.RELATIONAL, payload=None,
        ))
        connection.execute(migration_ledger.update().where(
            migration_ledger.c.source_id == legacy_source_id
        ).values(
            status=MigrationState.SWITCHED, claim=None, lease_at_ms=None,
            lintel_count=counts[0], glyph_count=counts[1],
            attempt_count=counts[2], mismatch_detail=None, updated_at_ms=now_ms(),
        ))
        connection.execute(audits.insert().values(
            id=new_id(), actor="system", action="migration.switched",
            subject=input_id, created_at_ms=now_ms(),
        ))
        # 旧底稿是否可清理取决于引用它的复核是否全部结束
        mark_retirable_if_idle(connection)


def _fetch(connection, table_name: str, source_id: str) -> list[dict]:
    table = metadata.tables[table_name]
    return [dict(row) for row in connection.execute(
        table.select().where(table.c.source_id == source_id)
    ).mappings()]
