"""新批次登记即新存法、关系化复核出证、零刻深与未测分离。"""

from sqlalchemy import select

from src.constants import Status, Storage
from src.models import sources
from src.repositories.batches import create_batch, read_batch
from src.repositories.runs import enqueue, get_run
from src.services.execution import execute_next
from src.domain.inputs import Payload

from tests.helpers import OPERATOR, ensure_operator


DATA = {
    "lintels": [
        {"lintel": "DOOR-22", "glyphs": [
            {"glyph": "G5", "attempts": [
                {"bit": "FINE", "depth_um": 0},
                {"bit": "FINE", "depth_um": None},
            ]},
            {"glyph": "G6", "attempts": []},
        ]},
        {"lintel": "DOOR-24", "glyphs": []},
    ],
    "min_depth_um": 200,
}


def test_new_batch_uses_relational_storage(sqlite_engine, monkeypatch):
    import src.repositories.batches as batches_repo

    monkeypatch.setattr(batches_repo, "BATCH_STORAGE", Storage.RELATIONAL)
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
    row = create_batch("新登记", Payload.model_validate(DATA), OPERATOR)

    stored = read_batch(row["id"])
    assert stored["storage"] == Storage.RELATIONAL
    assert stored["payload"] is None

    with sqlite_engine.connect() as conn:
        source = conn.execute(select(sources).where(
            sources.c.input_id == row["id"]
        )).mappings().one()
    assert source["storage"] == Storage.RELATIONAL
    assert source["legacy_payload"] is None
    assert source["min_depth_um"] == 200


def test_relational_run_produces_evidence(sqlite_engine, monkeypatch):
    import src.repositories.batches as batches_repo

    monkeypatch.setattr(batches_repo, "BATCH_STORAGE", Storage.RELATIONAL)
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
    batch = create_batch("新登记", Payload.model_validate(DATA), OPERATOR)
    queued = enqueue(batch["id"], OPERATOR)
    assert queued["source_id"] is not None

    assert execute_next() is True
    run = get_run(queued["id"])
    assert run["status"] == Status.SUCCEEDED
    depths = [row["depth_um"] for row in run["evidence"]["expanded"]]
    # 零刻深与未测在证据里仍可区分
    assert 0 in depths and None in depths
    statuses = {row["glyph"]: row["status"] for row in run["evidence"]["reviewed"]}
    assert statuses["G6"] == "remeasure"


def test_legacy_mode_keeps_json_draft(sqlite_engine, monkeypatch):
    import src.repositories.batches as batches_repo

    monkeypatch.setattr(batches_repo, "BATCH_STORAGE", Storage.LEGACY)
    with sqlite_engine.begin() as conn:
        ensure_operator(conn)
    batch = create_batch("旧模式", Payload.model_validate(DATA), OPERATOR)
    stored = read_batch(batch["id"])
    assert stored["storage"] == Storage.LEGACY
    assert stored["payload"] is not None
