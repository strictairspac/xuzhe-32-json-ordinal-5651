def reference_rows(lintels):
    for lintel_pos, lintel in enumerate(lintels, 1):
        base = {"lintel_pos": lintel_pos, "lintel": lintel.lintel}
        for glyph_pos, glyph in enumerate(lintel.glyphs or [None], 1):
            descriptor = base | {
                "glyph_pos": glyph_pos if glyph else None, "glyph": glyph.glyph if glyph else None,
            }
            attempts = glyph.attempts if glyph else []
            for attempt_pos, attempt in enumerate(attempts or [None], 1):
                yield descriptor | {
                    "attempt_pos": attempt_pos if attempt else None,
                    "bit": attempt.bit if attempt else None, "depth_um": attempt.depth_um if attempt else None,
                }
