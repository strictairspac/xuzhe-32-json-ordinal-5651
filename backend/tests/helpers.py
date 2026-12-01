"""集成测试辅助：在 SQLite 测试库里直接构造用户与两种存法的批次。"""

from src.constants import Storage
from src.domain.inputs import Payload
from src.encoding import checksum, new_id, now_ms
from src.models import inputs, users
from src.repositories.seed import insert_if_missing
from src.repositories.sources import create_relational_source, create_source
from src.security.passwords import hash_password


OPERATOR = "operator@demo.local"


def ensure_operator(connection, password="TestPass-2026"):
    insert_if_missing(connection, users, {
        "email": OPERATOR, "role": "operator", "password_hash": hash_password(password),
    }, "email")


def insert_legacy_batch(connection, data: dict, label: str = "旧批次") -> str:
    payload = Payload.model_validate(data)
    parsed = payload.model_dump(mode="json")
    batch_id = new_id()
    connection.execute(inputs.insert().values(
        id=batch_id, label=label, owner=OPERATOR, checksum=checksum(parsed),
        payload=parsed, is_demo=False, storage=Storage.LEGACY,
        created_at_ms=now_ms(),
    ))
    create_source(connection, batch_id, Storage.LEGACY, parsed,
                  min_depth_um=payload.min_depth_um)
    return batch_id


def insert_relational_batch(connection, data: dict, label: str = "新批次") -> str:
    payload = Payload.model_validate(data)
    batch_id = new_id()
    connection.execute(inputs.insert().values(
        id=batch_id, label=label, owner=OPERATOR,
        checksum=checksum(payload.model_dump(mode="json")),
        payload=None, is_demo=False, storage=Storage.RELATIONAL,
        created_at_ms=now_ms(),
    ))
    create_relational_source(connection, batch_id, payload)
    return batch_id
