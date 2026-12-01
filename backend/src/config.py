import os

from sqlalchemy import URL


PROJECT = os.environ["COMPOSE_PROJECT_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
REDIS_URL = os.environ["REDIS_URL"]
SEED_DEMO = os.getenv("SEED_DEMO", "true").lower() == "true"
DEMO_PASSWORD = os.environ["DEMO_PASSWORD"]
# 新批次登记时采用的存法：legacy=旧 JSON 底稿，relational=新关系化存法
BATCH_STORAGE = os.getenv("BATCH_STORAGE", "relational").lower()
if BATCH_STORAGE not in {"legacy", "relational"}:
    raise RuntimeError("BATCH_STORAGE must be 'legacy' or 'relational'")
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 characters")

if os.environ["DB_DRIVER"].startswith("sqlite"):
    # 测试/本地无容器场景：默认内存库，可由 SQLITE_URL 覆盖为文件库
    DATABASE = os.environ.get("SQLITE_URL", "sqlite+pysqlite:///:memory:")
else:
    DATABASE = URL.create(
        os.environ["DB_DRIVER"],
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host="db",
        database=os.environ["DB_NAME"],
    )
