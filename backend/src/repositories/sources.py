from sqlalchemy import and_, exists, select

from src.constants import SourceState, Status, Storage
from src.database import engine
from src.domain.inputs import Payload
from src.domain.relational import rows_from_payload
from src.encoding import new_id, now_ms
from src.models import (
    attempt_rows, glyph_rows, inputs, lintel_rows, migration_ledger, runs, sources,
)
from src.repositories.seed import insert_many_if_missing


def create_source(connection, input_id: str, storage: str,
                  legacy_payload: dict | None, min_depth_um: int | None = None) -> str:
    """在调用方事务内创建一份底稿。新存法底稿没有 legacy_payload。"""
    source_id = new_id()
    connection.execute(sources.insert().values(
        id=source_id, input_id=input_id, storage=storage,
        legacy_payload=legacy_payload, min_depth_um=min_depth_um,
        state=SourceState.ACTIVE, created_at_ms=now_ms(),
    ))
    return source_id


def create_relational_source(connection, input_id: str, payload: Payload) -> str:
    """新批次一登记就用新存法：建关系化底稿并写三层关系行。"""
    source_id = create_source(
        connection, input_id, Storage.RELATIONAL, None,
        min_depth_um=payload.min_depth_um,
    )
    lintels, glyphs, attempts = rows_from_payload(payload)
    insert_many_if_missing(
        connection, lintel_rows,
        [{"source_id": source_id, **row} for row in lintels],
        ("source_id", "lintel_pos"),
    )
    insert_many_if_missing(
        connection, glyph_rows,
        [{"source_id": source_id, **row} for row in glyphs],
        ("source_id", "lintel_pos", "glyph_pos"),
    )
    insert_many_if_missing(
        connection, attempt_rows,
        [{"source_id": source_id, **row} for row in attempts],
        ("source_id", "lintel_pos", "glyph_pos", "attempt_pos"),
    )
    return source_id


def copy_relational_rows(connection, target_source_id: str, payload: Payload) -> tuple[int, int, int]:
    """迁移时把嵌套底稿拆成关系行幂等写入；重试同一批不会重复入库。"""
    lintels, glyphs, attempts = rows_from_payload(payload)
    insert_many_if_missing(
        connection, lintel_rows,
        [{"source_id": target_source_id, **row} for row in lintels],
        ("source_id", "lintel_pos"),
    )
    insert_many_if_missing(
        connection, glyph_rows,
        [{"source_id": target_source_id, **row} for row in glyphs],
        ("source_id", "lintel_pos", "glyph_pos"),
    )
    insert_many_if_missing(
        connection, attempt_rows,
        [{"source_id": target_source_id, **row} for row in attempts],
        ("source_id", "lintel_pos", "glyph_pos", "attempt_pos"),
    )
    return len(lintels), len(glyphs), len(attempts)


def read_relational_rows(source_id: str) -> tuple[list[dict], list[dict], list[dict]]:
    with engine.connect() as connection:
        lintels = [dict(row) for row in connection.execute(
            select(lintel_rows).where(lintel_rows.c.source_id == source_id)
            .order_by(lintel_rows.c.lintel_pos)
        ).mappings()]
        glyphs = [dict(row) for row in connection.execute(
            select(glyph_rows).where(glyph_rows.c.source_id == source_id)
        ).mappings()]
        attempts = [dict(row) for row in connection.execute(
            select(attempt_rows).where(attempt_rows.c.source_id == source_id)
        ).mappings()]
    return lintels, glyphs, attempts


def mark_retirable_if_idle(connection) -> int:
    """没有未结束复核引用的旧底稿转为可清理，返回受影响行数。"""
    open_run = select(runs.c.id).where(
        runs.c.source_id == sources.c.id,
        runs.c.status.in_((Status.QUEUED, Status.RUNNING)),
    )
    idle = select(sources.c.id).where(
        sources.c.storage == Storage.LEGACY,
        sources.c.state == SourceState.ACTIVE,
        ~exists(open_run),
    )
    idle_ids = [row[0] for row in connection.execute(idle).all()]
    if not idle_ids:
        return 0
    result = connection.execute(sources.update().where(
        sources.c.id.in_(idle_ids)
    ).values(state=SourceState.RETIRABLE))
    return result.rowcount


def purge_retirable_sources(actor: str) -> list[str]:
    """清理可退役的旧底稿：清空 JSON 内容并留墓碑，关系化底稿不受影响。

    旧底稿只在所有引用它的复核结束后才会进入 retirable，因此清理绝不影响在途复核。
    """
    from src.repositories.audit import record

    purged: list[str] = []
    with engine.begin() as connection:
        rows = connection.execute(select(sources).where(
            sources.c.state == SourceState.RETIRABLE
        )).mappings().all()
        for row in rows:
            connection.execute(sources.update().where(sources.c.id == row["id"]).values(
                legacy_payload=None, state=SourceState.PURGED,
            ))
            record(connection, actor, "source.purged", row["id"])
            purged.append(row["id"])
    return purged


def legacy_batches_needing_migration() -> list[dict]:
    """仍以旧存法登记、且还没有迁移台账的批次（迁移编排据此自动排队）。"""
    already_queued = exists().where(migration_ledger.c.source_id == sources.c.id)
    query = select(inputs, sources.c.id.label("source_id")).join(
        sources, and_(sources.c.input_id == inputs.c.id,
                      sources.c.storage == Storage.LEGACY)
    ).where(
        inputs.c.storage == Storage.LEGACY,
        sources.c.state != SourceState.PURGED,
        ~already_queued,
    ).order_by(inputs.c.created_at_ms, inputs.c.id, sources.c.id)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings()]
