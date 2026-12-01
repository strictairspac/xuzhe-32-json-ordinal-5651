from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, ForeignKey, Index, Integer, MetaData, String, Table, Text,
)


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("email", String(160), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("password_hash", String(256), nullable=False),
)
inputs = Table(
    "input_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("label", String(100), nullable=False),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    # 旧存法时为整块 JSON 底稿；切换到关系化后不再作为读取来源
    Column("payload", JSON),
    Column("is_demo", Boolean, nullable=False),
    # 批次当前读取来源的存法：legacy / relational
    Column("storage", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("inputs_storage_order", "storage", "created_at_ms"),
)
# 复核所认领的底稿。同一批次在生命周期内可先后拥有旧 JSON 底稿和关系化底稿，
# run 入队时绑定其中一份，存法切换不影响已排队的复核。
sources = Table(
    "input_sources", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("storage", String(16), nullable=False),
    # 旧底稿保留原 JSON 内容；所有引用它的复核结束后清空并置为 purged
    Column("legacy_payload", JSON),
    # 关系化底稿的复核阈值；旧底稿阈值随 legacy_payload 保存
    Column("min_depth_um", Integer),
    Column("state", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("sources_input", "input_id"),
)
# 新存法：门楣 / 字格 / 试刻三层关系化序位表，自然键幂等可重入
lintel_rows = Table(
    "relational_lintels", metadata,
    Column("source_id", String(36), ForeignKey("input_sources.id"), primary_key=True),
    Column("lintel_pos", Integer, primary_key=True),
    Column("lintel", String(20), nullable=False),
)
glyph_rows = Table(
    "relational_glyphs", metadata,
    Column("source_id", String(36), ForeignKey("input_sources.id"), primary_key=True),
    Column("lintel_pos", Integer, primary_key=True),
    Column("glyph_pos", Integer, primary_key=True),
    Column("glyph", String(20), nullable=False),
)
attempt_rows = Table(
    "relational_attempts", metadata,
    Column("source_id", String(36), ForeignKey("input_sources.id"), primary_key=True),
    Column("lintel_pos", Integer, primary_key=True),
    Column("glyph_pos", Integer, primary_key=True),
    Column("attempt_pos", Integer, primary_key=True),
    Column("bit", String(20), nullable=False),
    # 零刻深落库为 0，未测保持 NULL，两者始终分开
    Column("depth_um", Integer),
)
# 逐批迁移台账：认领/租约保证中断重试，状态隔离对账失败的批次
migration_ledger = Table(
    "migration_ledger", metadata,
    Column("source_id", String(36), ForeignKey("input_sources.id"), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("lintel_count", Integer),
    Column("glyph_count", Integer),
    Column("attempt_count", Integer),
    Column("mismatch_detail", Text),
    Column("last_error", Text),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("updated_at_ms", BigInteger, nullable=False),
    Index("migration_status_order", "status", "created_at_ms"),
)
runs = Table(
    "runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    # 入队时认下的底稿；worker 始终按这份底稿的存法计算
    Column("source_id", String(36), ForeignKey("input_sources.id")),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("finished_at_ms", BigInteger),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("error", Text),
    Index("runs_claim_order", "status", "created_at_ms"),
    Index("runs_source", "source_id"),
)
results = Table(
    "run_evidence", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
)
audits = Table(
    "audit_events", metadata,
    Column("id", String(36), primary_key=True),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("action", String(24), nullable=False),
    Column("subject", String(36), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("audit_created", "created_at_ms"),
)
