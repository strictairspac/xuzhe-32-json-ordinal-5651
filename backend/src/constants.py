from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Storage(StrEnum):
    # 旧存法：整块 JSON 底稿
    LEGACY = "legacy"
    # 新存法：门楣/字格/试刻关系化序位表
    RELATIONAL = "relational"


class SourceState(StrEnum):
    # 底稿仍被未结束的复核引用，旧 JSON 不得清理
    ACTIVE = "active"
    # 引用它的复核全部结束，旧底稿可清理
    RETIRABLE = "retirable"
    # 旧底稿内容已清空（关系化底稿不受影响）
    PURGED = "purged"


class MigrationState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SWITCHED = "switched"
    MISMATCH = "mismatch"
    FAILED = "failed"


class Action(StrEnum):
    NEW_INPUT = "input.created"
    QUEUE = "run.queued"
    COMPLETE = "run.finished"
    MIGRATION_QUEUED = "migration.queued"
    MIGRATION_SWITCHED = "migration.switched"
    MIGRATION_MISMATCH = "migration.mismatch"
    MIGRATION_FAILED = "migration.failed"
    SOURCE_PURGED = "source.purged"


WRITERS = frozenset({Role.ADMIN, Role.OPERATOR})
LEASE_MS = 60_000
MAX_ATTEMPTS = 3
