"""复核底稿绑定与旧底稿清理门控。"""

from sqlalchemy import select

from src.constants import SourceState, Status, Storage
from src.models import inputs, sources
from src.repositories import migrations as ledger
from src.repositories.sources import purge_retirable_sources
from src.repositories.runs import enqueue, get_run
from src.services.execution import execute_next
from src.services.migration import run_next_migration

from tests.helpers import OPERATOR, ensure_operator, insert_legacy_batch


DATA = {
    "lintels": [{"lintel": "DOOR-22", "glyphs": [
        {"glyph": "G5", "attempts": [{"bit": "FINE", "depth_um": 240}]},
        {"glyph": "G6", "attempts": []},
    ]}],
    "min_depth_um": 200,
}


def test_queued_run_keeps_legacy_draft_after_switch(sqlite_engine):
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, DATA)
        legacy_source = conn.execute(select(sources.c.id).where(
            sources.c.input_id == batch_id, sources.c.storage == Storage.LEGACY
        )).scalar_one()

    # 复核先排队，认下旧底稿
    queued = enqueue(batch_id, OPERATOR)
    assert queued["source_id"] == legacy_source

    # 迁移在复核执行前完成、批次整批切换
    ledger.queue_pending("system")
    assert run_next_migration() is True
    with sqlite_engine.connect() as conn:
        assert conn.execute(select(inputs.c.storage).where(
            inputs.c.id == batch_id
        )).scalar_one() == Storage.RELATIONAL

    # 复核仍按认下的旧底稿执行并成功出证
    assert execute_next() is True
    run = get_run(queued["id"])
    assert run["status"] == Status.SUCCEEDED
    assert run["source_id"] == legacy_source
    assert run["evidence"]["ready"] is False  # G6 未测


def test_legacy_draft_purged_only_after_reviews_finish(sqlite_engine):
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, DATA)
        legacy_source = conn.execute(select(sources.c.id).where(
            sources.c.input_id == batch_id, sources.c.storage == Storage.LEGACY
        )).scalar_one()

    queued = enqueue(batch_id, OPERATOR)  # 在途复核引用旧底稿
    ledger.queue_pending("system")
    run_next_migration()

    # 复核未结束：旧底稿保持 active，清理不到它
    assert purge_retirable_sources("admin@demo.local") == []
    with sqlite_engine.connect() as conn:
        state = conn.execute(select(sources.c.state).where(
            sources.c.id == legacy_source
        )).scalar_one()
        assert state == SourceState.ACTIVE

    # 复核结束：旧底稿转 retirable，随后可清空内容并留 purged 墓碑
    assert execute_next() is True
    purged = purge_retirable_sources("admin@demo.local")
    assert purged == [legacy_source]
    with sqlite_engine.connect() as conn:
        row = conn.execute(select(sources).where(
            sources.c.id == legacy_source
        )).mappings().one()
        assert row["state"] == SourceState.PURGED
        assert row["legacy_payload"] is None
        # 关系化底稿不受清理影响
        relational = conn.execute(select(sources).where(
            sources.c.input_id == batch_id,
            sources.c.storage == Storage.RELATIONAL,
        )).mappings().one()
        assert relational["state"] == SourceState.ACTIVE


def test_new_runs_after_switch_use_relational_draft(sqlite_engine):
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, DATA)
    ledger.queue_pending("system")
    run_next_migration()

    queued = enqueue(batch_id, OPERATOR)
    with sqlite_engine.connect() as conn:
        source = conn.execute(select(sources).where(
            sources.c.id == queued["source_id"]
        )).mappings().one()
    assert source["storage"] == Storage.RELATIONAL
    assert execute_next() is True
    assert get_run(queued["id"])["status"] == Status.SUCCEEDED
