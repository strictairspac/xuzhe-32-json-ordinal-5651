"""新存法领域逻辑：关系行往返、空位占位、零刻深/未测分离、对账。"""

from src.domain.inputs import Payload
from src.domain.reference import reference_rows
from src.domain.relational import expand_relational, reconcile, rows_from_payload


SAMPLE = {
    "lintels": [
        {"lintel": "DOOR-22", "glyphs": [
            {"glyph": "G5", "attempts": [
                {"bit": "FINE", "depth_um": 240},
                {"bit": "FINE", "depth_um": None},
            ]},
            {"glyph": "G5", "attempts": [
                {"bit": "WIDE", "depth_um": 190},
                {"bit": "FINE", "depth_um": 160},
            ]},
            {"glyph": "G6", "attempts": []},
        ]},
        {"lintel": "DOOR-24", "glyphs": []},
    ],
    "min_depth_um": 200,
}


def payload():
    return Payload.model_validate(SAMPLE)


def test_round_trip_matches_reference_rows():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    rebuilt = expand_relational(lintels, glyphs, attempts)
    assert rebuilt == list(reference_rows(p.lintels))


def test_zero_depth_and_unmeasured_stay_distinct():
    p = Payload.model_validate({
        "lintels": [{"lintel": "D-1", "glyphs": [
            {"glyph": "G1", "attempts": [
                {"bit": "FINE", "depth_um": 0},
                {"bit": "WIDE", "depth_um": None},
            ]},
        ]}],
        "min_depth_um": 10,
    })
    lintels, glyphs, attempts = rows_from_payload(p)
    depths = {row["attempt_pos"]: row["depth_um"] for row in attempts}
    assert depths == {1: 0, 2: None}
    rebuilt = expand_relational(lintels, glyphs, attempts)
    assert [row["depth_um"] for row in rebuilt] == [0, None]


def test_blank_lintel_and_empty_glyph_keep_placeholders():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    rebuilt = expand_relational(lintels, glyphs, attempts)
    blank_lintel = next(row for row in rebuilt if row["lintel"] == "DOOR-24")
    assert blank_lintel["glyph_pos"] is None and blank_lintel["attempt_pos"] is None
    empty_glyph = next(
        row for row in rebuilt
        if row["lintel"] == "DOOR-22" and row["glyph"] == "G6"
    )
    assert empty_glyph["attempt_pos"] is None and empty_glyph["depth_um"] is None


def test_reconcile_accepts_identical_sequences():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    ok, problems = reconcile(p, expand_relational(lintels, glyphs, attempts))
    assert ok and problems == []


def test_reconcile_detects_single_bad_depth():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    # 篡改一笔刻深：零刻深被误写成未测，对账必须报错
    attempts[0]["depth_um"] = None
    ok, problems = reconcile(p, expand_relational(lintels, glyphs, attempts))
    assert not ok
    assert any("depth_um" in item for item in problems)


def test_reconcile_detects_dropped_attempt():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    ok, problems = reconcile(p, expand_relational(lintels, glyphs, attempts[1:]))
    assert not ok
    assert any("行数不一致" in item for item in problems)


def test_repeated_glyph_numbers_keep_positional_identity():
    p = payload()
    lintels, glyphs, attempts = rows_from_payload(p)
    g5_positions = sorted(row["glyph_pos"] for row in glyphs if row["glyph"] == "G5")
    assert g5_positions == [1, 2]
    rebuilt = expand_relational(lintels, glyphs, attempts)
    second_g5 = [row for row in rebuilt
                 if row["lintel"] == "DOOR-22" and row["glyph_pos"] == 2]
    assert [row["depth_um"] for row in second_g5] == [190, 160]
