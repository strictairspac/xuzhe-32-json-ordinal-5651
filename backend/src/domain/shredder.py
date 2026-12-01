import json

from sqlalchemy import text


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
    source = json.dumps([record.model_dump() for record in lintels])
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(EXPAND, {"source": source}).mappings()]
