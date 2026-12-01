from itertools import groupby


def evaluate(expanded, minimum):
    key = lambda row: (row["lintel_pos"], row["glyph_pos"])
    reviewed = []
    for _, group in groupby(expanded, key):
        attempts = list(group)
        start = attempts[0]
        measured = [row for row in attempts if row["depth_um"] is not None]
        latest = measured[-1] if measured else None
        if start["glyph_pos"] is None:
            result = "blank_lintel"
        elif latest is None:
            result = "remeasure"
        else:
            result = "ready" if latest["depth_um"] >= minimum else "recut"
        reviewed.append({
            "lintel": start["lintel"], "glyph": start["glyph"], "glyph_pos": start["glyph_pos"],
            "attempts": sum(row["attempt_pos"] is not None for row in attempts),
            "chosen_attempt": latest["attempt_pos"] if latest else None,
            "chosen_depth_um": latest["depth_um"] if latest else None,
            "status": result,
        })
    return reviewed
