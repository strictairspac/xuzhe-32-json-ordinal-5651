from sqlalchemy import and_, or_, select

from src.constants import Action, LEASE_MS, MAX_ATTEMPTS, Status, Storage
from src.database import engine
from src.encoding import checksum, new_id, now_ms
from src.models import inputs, results, runs, sources
from src.repositories.audit import record
from src.repositories.sources import mark_retirable_if_idle


public = [column for column in runs.c if column.name not in {"claim", "lease_at_ms"}]


def enqueue(batch_id: str, actor: str):
    """复核排队时认下当前底稿；之后批次切换存法也照这份底稿做。"""
    with engine.begin() as connection:
        batch = connection.execute(select(inputs).where(
            inputs.c.id == batch_id
        )).mappings().first()
        if batch is None:
            return None
        source = connection.execute(select(sources).where(
            sources.c.input_id == batch_id,
            sources.c.storage == batch["storage"],
        ).order_by(sources.c.created_at_ms.desc(), sources.c.id.desc()).limit(1)
        ).mappings().first()
        if source is None:
            # 兼容迁移前已登记、尚未补底稿的旧批次
            source = connection.execute(select(sources).where(
                sources.c.input_id == batch_id
            ).order_by(sources.c.created_at_ms.desc()).limit(1)).mappings().first()
        row = {
            "id": new_id(), "input_id": batch_id,
            "source_id": source["id"] if source else None,
            "actor": actor, "status": Status.QUEUED, "attempts": 0,
            "created_at_ms": now_ms(),
        }
        connection.execute(runs.insert().values(**row))
        record(connection, actor, Action.QUEUE, row["id"])
    return row


def claim_next():
    with engine.begin() as connection:
        now = now_ms()
        claimable = or_(
            runs.c.status == Status.QUEUED,
            and_(runs.c.status == Status.RUNNING, runs.c.lease_at_ms <= now),
        )
        query = select(runs).where(claimable).order_by(runs.c.created_at_ms, runs.c.id)
        row = connection.execute(query.limit(1).with_for_update(skip_locked=True)).mappings().first()
        if row is None:
            return None
        if row["attempts"] >= MAX_ATTEMPTS:
            connection.execute(runs.update().where(runs.c.id == row["id"]).values(
                status=Status.FAILED, finished_at_ms=now, claim=None, lease_at_ms=None,
                error="Execution lease expired repeatedly",
            ))
            _release_sources(connection)
            record(connection, row["actor"], Action.COMPLETE, row["id"])
            return None
        claim = new_id()
        connection.execute(runs.update().where(runs.c.id == row["id"]).values(
            status=Status.RUNNING, attempts=row["attempts"] + 1,
            claim=claim, lease_at_ms=now + LEASE_MS,
        ))
        source = _load_source(connection, row)
        return row["id"], claim, row["actor"], source


def _load_source(connection, run_row) -> dict:
    """按 run 绑定的底稿取数；没有绑定信息时回退到批次当前存法。"""
    source = None
    if run_row["source_id"] is not None:
        source = connection.execute(select(sources).where(
            sources.c.id == run_row["source_id"]
        )).mappings().first()
    if source is None:
        batch = connection.execute(select(inputs).where(
            inputs.c.id == run_row["input_id"]
        )).mappings().first()
        source = connection.execute(select(sources).where(
            sources.c.input_id == run_row["input_id"],
            sources.c.storage == batch["storage"],
        ).order_by(sources.c.created_at_ms.desc()).limit(1)).mappings().first()
    if source is None:
        # 最旧数据的兜底：直接读批次上的 JSON
        batch = connection.execute(select(inputs).where(
            inputs.c.id == run_row["input_id"]
        )).mappings().first()
        return {"id": None, "storage": Storage.LEGACY, "legacy_payload": batch["payload"]}
    if source["storage"] == Storage.LEGACY and source["legacy_payload"] is None:
        batch = connection.execute(select(inputs).where(
            inputs.c.id == run_row["input_id"]
        )).mappings().first()
        source = dict(source)
        source["legacy_payload"] = batch["payload"]
    return dict(source)


def finish(run_id: str, claim: str, actor: str, evidence=None, error=None) -> bool:
    with engine.begin() as connection:
        statement = runs.update().where(
            runs.c.id == run_id, runs.c.claim == claim, runs.c.status == Status.RUNNING,
        ).values(
            status=Status.FAILED if error else Status.SUCCEEDED, finished_at_ms=now_ms(),
            claim=None, lease_at_ms=None, error=error,
        )
        if connection.execute(statement).rowcount != 1:
            return False
        if error is None:
            connection.execute(results.insert().values(
                run_id=run_id, checksum=checksum(evidence), evidence=evidence,
            ))
        record(connection, actor, Action.COMPLETE, run_id)
        # 复核结束可能让旧底稿满足清理条件
        _release_sources(connection)
        return True


def _release_sources(connection) -> None:
    mark_retirable_if_idle(connection)


def get_run(run_id: str):
    query = select(*public, results.c.evidence, results.c.checksum).select_from(
        runs.outerjoin(results, runs.c.id == results.c.run_id)
    ).where(runs.c.id == run_id)
    with engine.connect() as connection:
        row = connection.execute(query).mappings().first()
        return dict(row) if row else None


def list_runs(limit: int, offset: int):
    results_query = select(*public).order_by(runs.c.created_at_ms.desc(), runs.c.id.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(results_query.limit(limit).offset(offset)).mappings()]
