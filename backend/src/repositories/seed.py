from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


def insert_if_missing(connection, table, values: dict, natural_key: str) -> None:
    """按自然键幂等写入：行已存在时不改动，保证中断重试不产生重复数据。"""
    dialect = connection.dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=[natural_key])
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(**values).on_conflict_do_nothing(index_elements=[natural_key])
    else:
        base = mysql_insert(table).values(**values)
        statement = base.on_duplicate_key_update(**{natural_key: table.c[natural_key]})
    connection.execute(statement)


def insert_many_if_missing(connection, table, rows: list[dict], natural_keys: tuple[str, ...]) -> None:
    """复合自然键的批量幂等写入，空列表直接返回。"""
    if not rows:
        return
    dialect = connection.dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(rows).on_conflict_do_nothing(index_elements=natural_keys)
    elif dialect == "sqlite":
        statement = sqlite_insert(table).values(rows).on_conflict_do_nothing(index_elements=natural_keys)
    else:
        base = mysql_insert(table).values(rows)
        assignments = {key: table.c[key] for key in natural_keys}
        statement = base.on_duplicate_key_update(**assignments)
    connection.execute(statement)
