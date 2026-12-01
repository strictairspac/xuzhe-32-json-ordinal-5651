"""从关系化底稿重建可校验的 Payload，供复核计算复用同一套领域逻辑。"""

from sqlalchemy import select

from src.database import engine
from src.domain.inputs import Payload
from src.models import attempt_rows, glyph_rows, lintel_rows, sources


def payload_from_source(source_id: str) -> Payload:
    with engine.connect() as connection:
        source = connection.execute(select(sources).where(
            sources.c.id == source_id
        )).mappings().one()
        lintels = connection.execute(select(lintel_rows).where(
            lintel_rows.c.source_id == source_id
        ).order_by(lintel_rows.c.lintel_pos)).mappings().all()
        glyphs = connection.execute(select(glyph_rows).where(
            glyph_rows.c.source_id == source_id
        )).mappings().all()
        attempts = connection.execute(select(attempt_rows).where(
            attempt_rows.c.source_id == source_id
        )).mappings().all()

    glyph_index: dict[tuple[int, int], dict] = {}
    for row in glyphs:
        glyph_index[(row["lintel_pos"], row["glyph_pos"])] = {
            "glyph": row["glyph"], "attempts": [],
        }
    for row in attempts:
        glyph_index[(row["lintel_pos"], row["glyph_pos"])]["attempts"].append(
            (row["attempt_pos"], {"bit": row["bit"], "depth_um": row["depth_um"]})
        )

    lintel_payload = []
    for lintel in lintels:
        positions = sorted(pos for (lintel_pos, pos) in glyph_index if lintel_pos == lintel["lintel_pos"])
        lintel_glyphs = []
        for glyph_pos in positions:
            entry = glyph_index[(lintel["lintel_pos"], glyph_pos)]
            ordered_attempts = [item for _, item in sorted(entry["attempts"], key=lambda pair: pair[0])]
            lintel_glyphs.append({"glyph": entry["glyph"], "attempts": ordered_attempts})
        lintel_payload.append({"lintel": lintel["lintel"], "glyphs": lintel_glyphs})

    return Payload.model_validate({
        "lintels": lintel_payload,
        "min_depth_um": source["min_depth_um"],
    })
