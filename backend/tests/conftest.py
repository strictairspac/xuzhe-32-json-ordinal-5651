"""测试夹具：SQLite 内存库 + 桩 Redis，让整套迁移逻辑脱离 MySQL/容器运行。

src.config 在导入时读取环境变量，因此这里先于 src 包导入完成注入，
并把 src.database.engine 替换为 SQLite 引擎。
"""

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

os.environ.setdefault("COMPOSE_PROJECT_NAME", "workshop-test")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-0123456789")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("DEMO_PASSWORD", "TestPass-2026")
os.environ.setdefault("SEED_DEMO", "false")
os.environ.setdefault("DB_DRIVER", "sqlite")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ.setdefault("DB_NAME", "test")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

import src.database as database
from src.models import metadata


@pytest.fixture
def sqlite_engine(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)
    monkeypatch.setattr(database, "engine", engine)
    # 各仓储模块以 `from src.database import engine` 方式持有引用，需要一并替换
    for module_name in list(sys.modules):
        module = sys.modules[module_name]
        if module_name.startswith("src.") and getattr(module, "engine", None) is not None:
            monkeypatch.setattr(module, "engine", engine, raising=False)
    yield engine
    engine.dispose()


@pytest.fixture
def fake_cache(monkeypatch):
    class _FakeRedis:
        def __init__(self):
            self.store = {}

        def set(self, key, value, ex=None):
            self.store[key] = value

        def get(self, key):
            return self.store.get(key)

        def delete(self, key):
            self.store.pop(key, None)

        def ping(self):
            return True

        def ttl(self, key):
            return 12 if key in self.store else -2

    fake = _FakeRedis()
    monkeypatch.setattr(database, "cache", fake)
    for module_name in list(sys.modules):
        module = sys.modules[module_name]
        if module_name.startswith("src.") and getattr(module, "cache", None) is not None:
            monkeypatch.setattr(module, "cache", fake, raising=False)
    return fake
