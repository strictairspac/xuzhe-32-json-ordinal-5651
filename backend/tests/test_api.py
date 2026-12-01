"""HTTP 端到端：鉴权、迁移管理接口的权限与行为。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from src.constants import MigrationState, Storage
from src.main import app
from src.models import sources, users
from src.repositories.seed import insert_if_missing
from src.security.passwords import hash_password
from src.security.tokens import issue

from tests.helpers import OPERATOR, ensure_operator, insert_legacy_batch


ADMIN = "admin@demo.local"


@pytest.fixture
def client(sqlite_engine, fake_cache):
    with TestClient(app) as test_client:
        yield test_client


def _auth(email):
    return {"Authorization": f"Bearer {issue(email)}"}


def _seed_users(connection):
    ensure_operator(connection)
    insert_if_missing(connection, users, {
        "email": ADMIN, "role": "admin", "password_hash": hash_password("TestPass-2026"),
    }, "email")


def test_migration_endpoints_require_admin(client, sqlite_engine):
    with sqlite_engine.begin() as conn:
        _seed_users(conn)
    assert client.get("/api/migrations", headers=_auth(OPERATOR)).status_code == 403
    assert client.post("/api/migrations/queue", headers=_auth(OPERATOR)).status_code == 403
    assert client.get("/api/migrations", headers=_auth(ADMIN)).status_code == 200


def test_queue_and_watch_migration_over_http(client, sqlite_engine):
    with sqlite_engine.begin() as conn:
        _seed_users(conn)
        batch_id = insert_legacy_batch(conn, {
            "lintels": [{"lintel": "D-9", "glyphs": [
                {"glyph": "G1", "attempts": [
                    {"bit": "FINE", "depth_um": 0},
                    {"bit": "WIDE", "depth_um": None},
                ]},
            ]}],
            "min_depth_um": 5,
        })
        legacy_source = conn.execute(select(sources.c.id).where(
            sources.c.input_id == batch_id, sources.c.storage == Storage.LEGACY
        )).scalar_one()

    reply = client.post("/api/migrations/queue", headers=_auth(ADMIN))
    assert reply.status_code == 202 and reply.json() == {"queued": 1}
    # 幂等：再次排队不新增
    assert client.post("/api/migrations/queue", headers=_auth(ADMIN)).json() == {"queued": 0}

    listing = client.get("/api/migrations", headers=_auth(ADMIN)).json()["items"]
    assert len(listing) == 1 and listing[0]["status"] == MigrationState.PENDING

    # 无匹配的重试返回 404
    retry = client.post(f"/api/migrations/{legacy_source}/retry", headers=_auth(ADMIN))
    assert retry.status_code == 404


def test_purge_endpoint_guards_active_drafts(client, sqlite_engine):
    with sqlite_engine.begin() as conn:
        _seed_users(conn)
        insert_legacy_batch(conn, {
            "lintels": [{"lintel": "D-1", "glyphs": []}], "min_depth_um": 1,
        })
    # 没有可清理底稿时返回空列表，且不允许操作员调用
    assert client.post("/api/migrations/purge", headers=_auth(ADMIN)).json() == {"purged": []}
    assert client.post("/api/migrations/purge", headers=_auth(OPERATOR)).status_code == 403


def test_health_reports_worker(client, sqlite_engine, fake_cache):
    from src.database import worker_key

    fake_cache.set(worker_key, "online")
    body = client.get("/health").json()
    assert body["status"] == "ready"
    assert body["worker_online"] is True
