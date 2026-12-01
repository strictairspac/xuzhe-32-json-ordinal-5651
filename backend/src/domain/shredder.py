import json

from sqlalchemy import text

from .reference import reference_rows


EXPAND = text("""
    SELECT lintel_pos, lintel, glyph_pos, glyph, attempt_pos, bit, depth_um
    FROM JSON_TABLE(:source, '$[*]' COLUMNS (
        lintel_pos FOR ORDINALITY,
        lintel VARCHAR(20) PATH '$.lintel',
        NESTED PATH '$.glyphs[*]' COLUMNS (
            glyph_pos FOR ORDINALITY,
            glyph VARCHAR(20) PATH '$.glyph',
            NESTED PATH '$.attempts[*]' COLUMNS (
                attempt_pos FOR ORDINALITY,
                bit VARCHAR(20) PATH '$.bit',
                depth_um INT PATH '$.depth_um'
            )
        )
    )) AS expansion
    ORDER BY lintel_pos, glyph_pos, attempt_pos
""")


def expand(db, lintels):
    """旧存法展开：MySQL 用两层 NESTED PATH + FOR ORDINALITY；
    其他方言（测试环境）用等价的 Python 基准展开，序位规则完全一致。"""
    if db.dialect.name != "mysql":
        return list(reference_rows(lintels))
    source = json.dumps([record.model_dump() for record in lintels])
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(EXPAND, {"source": source}).mappings()]
