from sqlalchemy import select

from src.config import BATCH_STORAGE
from src.constants import Action, Storage
from src.database import engine
from src.domain.inputs import Payload
from src.encoding import checksum, new_id, now_ms
from src.models import inputs
from src.repositories.audit import record
from src.repositories.sources import create_relational_source, create_source


def create_batch(label: str, payload: Payload, owner: str) -> dict:
    """登记新批次。切换点之后一登记就走新存法，旧存法模式保留整块 JSON 底稿。"""
    parsed = payload.model_dump(mode="json")
    row = {
        "id": new_id(), "label": label, "owner": owner,
        "checksum": checksum(parsed), "is_demo": False,
        "storage": BATCH_STORAGE, "created_at_ms": now_ms(),
        # 新存法下不再把 JSON 当作读取来源
        "payload": parsed if BATCH_STORAGE == Storage.LEGACY else None,
    }
    with engine.begin() as connection:
        connection.execute(inputs.insert().values(**row))
        if BATCH_STORAGE == Storage.LEGACY:
            create_source(connection, row["id"], Storage.LEGACY, parsed,
                          min_depth_um=payload.min_depth_um)
        else:
            create_relational_source(connection, row["id"], payload)
        record(connection, owner, Action.NEW_INPUT, row["id"])
    return row


def read_batch(batch_id: str) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(select(inputs).where(inputs.c.id == batch_id)).mappings().first()
        return dict(row) if row else None


def list_batches(limit: int, offset: int):
    columns = [column for column in inputs.c if column.name != "payload"]
    query = select(*columns).order_by(inputs.c.created_at_ms.desc(), inputs.c.id.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query.limit(limit).offset(offset)).mappings()]
