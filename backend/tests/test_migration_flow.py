"""逐批迁移主流程：对账切换、失败隔离、中断重试、不重复入库。"""

from sqlalchemy import func, select

import src.services.migration as migration_service
from src.constants import MigrationState, Status, Storage
from src.domain.inputs import Payload
from src.models import (
    attempt_rows, glyph_rows, inputs, lintel_rows, migration_ledger, sources,
)
from src.repositories import migrations as ledger
from src.repositories.runs import enqueue, get_run
from src.services.execution import execute_next
from src.services.migration import run_next_migration

from tests.helpers import OPERATOR, ensure_operator, insert_legacy_batch


def _legacy_data():
    return {
        "lintels": [
            {"lintel": "DOOR-22", "glyphs": [
                {"glyph": "G5", "attempts": [
                    {"bit": "FINE", "depth_um": 240},
                    {"bit": "FINE", "depth_um": None},
                ]},
                {"glyph": "G5", "attempts": [
                    {"bit": "WIDE", "depth_um": 190},
                    {"bit": "FINE", "depth_um": 160},
                ]},
                {"glyph": "G6", "attempts": []},
            ]},
            {"lintel": "DOOR-24", "glyphs": []},
        ],
        "min_depth_um": 200,
    }


def test_migration_switches_batch_after_reconcile(sqlite_engine):
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, _legacy_data())
        legacy_source_id = conn.execute(select(sources.c.id).where(
            sources.c.input_id == batch_id
        )).scalar_one()

    queued = ledger.queue_pending("system")
    assert len(queued) == 1 and queued[0]["source_id"] == legacy_source_id
    # 重复排队不重复入库
    assert ledger.queue_pending("system") == []

    assert run_next_migration() is True

    with sqlite_engine.connect() as conn:
        batch = conn.execute(select(inputs).where(inputs.c.id == batch_id)).mappings().one()
        entry = conn.execute(select(migration_ledger).where(
            migration_ledger.c.source_id == legacy_source_id
        )).mappings().one()
        new_source = conn.execute(select(sources).where(
            sources.c.input_id == batch_id,
            sources.c.storage == Storage.RELATIONAL,
        )).mappings().one()
        n_lintels = conn.scalar(select(func.count()).select_from(lintel_rows).where(
            lintel_rows.c.source_id == new_source["id"]))
        n_attempts = conn.scalar(select(func.count()).select_from(attempt_rows).where(
            attempt_rows.c.source_id == new_source["id"]))

    assert batch["storage"] == Storage.RELATIONAL
    assert batch["payload"] is None
    assert entry["status"] == MigrationState.SWITCHED
    assert (entry["lintel_count"], entry["glyph_count"], entry["attempt_count"]) == (2, 3, 4)
    assert n_lintels == 2 and n_attempts == 4
    assert run_next_migration() is False  # 队列已空


def test_mismatched_batch_stays_legacy_and_others_continue(sqlite_engine, monkeypatch):
    bad_data = _legacy_data()
    bad_data["lintels"][0]["lintel"] = "DOOR-77"  # 坏批次的确定性标识
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        bad_batch = insert_legacy_batch(conn, bad_data, label="对不上的批")
        good_batch = insert_legacy_batch(conn, _legacy_data(), label="正常批")
        bad_source = conn.execute(select(sources.c.id).where(
            sources.c.input_id == bad_batch
        )).scalar_one()

    ledger.queue_pending("system")
    original = migration_service.reconcile

    def flaky(payload, rows):
        # 仅让坏批次对账失败，其他批次的对账结果不受影响（与认领顺序无关）
        if payload.lintels and payload.lintels[0].lintel == "DOOR-77":
            return False, ["注入差异：第 1 行字段 depth_um 不一致"]
        return original(payload, rows)

    monkeypatch.setattr(migration_service, "reconcile", flaky)
    assert run_next_migration() is True  # 处理一个批次
    assert run_next_migration() is True  # 处理另一个批次（patch 仍在，坏批必失败）
    assert run_next_migration() is False  # 队列已空

    with sqlite_engine.connect() as conn:
        bad = conn.execute(select(inputs).where(inputs.c.id == bad_batch)).mappings().one()
        good = conn.execute(select(inputs).where(inputs.c.id == good_batch)).mappings().one()
        entry = conn.execute(select(migration_ledger).where(
            migration_ledger.c.source_id == bad_source
        )).mappings().one()
    assert bad["storage"] == Storage.LEGACY and bad["payload"] is not None
    assert good["storage"] == Storage.RELATIONAL
    assert entry["status"] == MigrationState.MISMATCH
    assert "注入差异" in entry["mismatch_detail"]

    # 对不上的批次照旧能出交版清单
    queued = enqueue(bad_batch, OPERATOR)
    assert execute_next() is True
    assert get_run(queued["id"])["status"] == Status.SUCCEEDED

    # 人工重试后迁移成功（先撤销故障注入）
    monkeypatch.setattr(migration_service, "reconcile", original)
    assert ledger.retry_mismatch(bad_source) is not None
    assert run_next_migration() is True
    with sqlite_engine.connect() as conn:
        entry = conn.execute(select(migration_ledger).where(
            migration_ledger.c.source_id == bad_source
        )).mappings().one()
        bad = conn.execute(select(inputs).where(inputs.c.id == bad_batch)).mappings().one()
    assert entry["status"] == MigrationState.SWITCHED
    assert bad["storage"] == Storage.RELATIONAL


def test_interrupted_retry_does_not_duplicate_rows(sqlite_engine, monkeypatch):
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, _legacy_data())

    ledger.queue_pending("system")

    calls = {"count": 0}
    real_copy = migration_service.copy_relational_rows

    def copy_once(connection, source_id, payload):
        calls["count"] += 1
        result = real_copy(connection, source_id, payload)
        if calls["count"] == 1:
            # 模拟在写完关系行、整批切换前崩溃：整个事务回滚，由 worker 记为失败
            raise RuntimeError("simulated crash before switch")
        return result

    monkeypatch.setattr(migration_service, "copy_relational_rows", copy_once)
    # run_next_migration 像 worker 一样吞掉异常并把任务释放回 pending
    assert run_next_migration() is True
    monkeypatch.setattr(migration_service, "copy_relational_rows", real_copy)

    with sqlite_engine.connect() as conn:
        entry = conn.execute(select(migration_ledger)).mappings().one()
        assert entry["status"] == MigrationState.PENDING
        assert entry["attempts"] == 1
        # 回滚后没有留下半成品关系化底稿
        assert conn.scalar(select(func.count()).select_from(sources).where(
            sources.c.input_id == batch_id,
            sources.c.storage == Storage.RELATIONAL,
        )) == 0

    # 中断后重试：同一批次成功切换，且只入库一份关系行
    assert run_next_migration() is True
    with sqlite_engine.begin() as conn:
        new_source = conn.execute(select(sources).where(
            sources.c.input_id == batch_id,
            sources.c.storage == Storage.RELATIONAL,
        )).mappings().one()
        counts = (
            conn.scalar(select(func.count()).select_from(lintel_rows).where(
                lintel_rows.c.source_id == new_source["id"])),
            conn.scalar(select(func.count()).select_from(glyph_rows).where(
                glyph_rows.c.source_id == new_source["id"])),
            conn.scalar(select(func.count()).select_from(attempt_rows).where(
                attempt_rows.c.source_id == new_source["id"])),
        )
        entry = conn.execute(select(migration_ledger)).mappings().one()
    assert counts == (2, 3, 4)  # 没有重复入库
    assert entry["status"] == MigrationState.SWITCHED


def test_relational_row_inserts_are_idempotent(sqlite_engine):
    """即使中断时关系行已落库，按自然键重写也不产生重复行。"""
    from src.repositories.sources import copy_relational_rows, create_source
    from src.constants import Storage

    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
        batch_id = insert_legacy_batch(conn, _legacy_data())
        source_id = create_source(
            conn, batch_id, Storage.RELATIONAL, None, min_depth_um=200,
        )
        payload = Payload.model_validate(_legacy_data())
        first = copy_relational_rows(conn, source_id, payload)
        second = copy_relational_rows(conn, source_id, payload)  # 重试重放
    assert first == second == (2, 3, 4)
    with sqlite_engine.connect() as conn:
        counts = (
            conn.scalar(select(func.count()).select_from(lintel_rows).where(
                lintel_rows.c.source_id == source_id)),
            conn.scalar(select(func.count()).select_from(glyph_rows).where(
                glyph_rows.c.source_id == source_id)),
            conn.scalar(select(func.count()).select_from(attempt_rows).where(
                attempt_rows.c.source_id == source_id)),
        )
    assert counts == (2, 3, 4)
