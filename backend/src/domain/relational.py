"""新存法（关系化序位表）的领域逻辑。

身份由门楣号 + 字格序位组成，字格号可复用；零刻深以 0 落库，未测保持 NULL，
两者从写入到对账始终分开。展开序列中空门楣、空字格仍保留占位行，
占位规则与 domain.reference 保持一致。
"""

from .inputs import Payload


def rows_from_payload(payload: Payload) -> tuple[list[dict], list[dict], list[dict]]:
    """把校验后的嵌套 payload 拆成三类关系行，全部携带自然序位键。"""
    lintels, glyphs, attempts = [], [], []
    for lintel_pos, lintel in enumerate(payload.lintels, 1):
        lintels.append({"lintel_pos": lintel_pos, "lintel": lintel.lintel})
        for glyph_pos, glyph in enumerate(lintel.glyphs, 1):
            glyphs.append({
                "lintel_pos": lintel_pos, "glyph_pos": glyph_pos, "glyph": glyph.glyph,
            })
            for attempt_pos, attempt in enumerate(glyph.attempts, 1):
                attempts.append({
                    "lintel_pos": lintel_pos, "glyph_pos": glyph_pos,
                    "attempt_pos": attempt_pos, "bit": attempt.bit,
                    # None 保持为 NULL，绝不改写成 0
                    "depth_um": attempt.depth_um,
                })
    return lintels, glyphs, attempts


def expand_relational(lintels: list[dict], glyphs: list[dict], attempts: list[dict]) -> list[dict]:
    """从关系行还原展开序列，空门楣/空字格补占位行，顺序即原序。"""
    glyph_index: dict[int, list[dict]] = {}
    for row in sorted(glyphs, key=lambda item: (item["lintel_pos"], item["glyph_pos"])):
        glyph_index.setdefault(row["lintel_pos"], []).append(row)
    attempt_index: dict[tuple[int, int], list[dict]] = {}
    for row in attempts:
        attempt_index.setdefault((row["lintel_pos"], row["glyph_pos"]), []).append(row)

    expanded: list[dict] = []
    for lintel in sorted(lintels, key=lambda item: item["lintel_pos"]):
        lintel_pos = lintel["lintel_pos"]
        base = {"lintel_pos": lintel_pos, "lintel": lintel["lintel"]}
        lintel_glyphs = glyph_index.get(lintel_pos)
        if not lintel_glyphs:
            # 空门楣占位：无字格、无试刻
            expanded.append(base | {
                "glyph_pos": None, "glyph": None,
                "attempt_pos": None, "bit": None, "depth_um": None,
            })
            continue
        for glyph in lintel_glyphs:
            descriptor = base | {"glyph_pos": glyph["glyph_pos"], "glyph": glyph["glyph"]}
            glyph_attempts = sorted(
                attempt_index.get((lintel_pos, glyph["glyph_pos"]), []),
                key=lambda item: item["attempt_pos"],
            )
            if not glyph_attempts:
                # 空字格占位：无试刻
                expanded.append(descriptor | {
                    "attempt_pos": None, "bit": None, "depth_um": None,
                })
                continue
            for attempt in glyph_attempts:
                expanded.append(descriptor | {
                    "attempt_pos": attempt["attempt_pos"],
                    "bit": attempt["bit"],
                    "depth_um": attempt["depth_um"],
                })
    return expanded


def reconcile(payload: Payload, relational_expanded: list[dict]) -> tuple[bool, list[str]]:
    """三方对账的核心：关系行还原序列必须与嵌套底稿的 Python 基准序列逐行一致。

    零刻深(0)与未测(NULL)按值直接比较，任何一处不同都视为对账失败，
    返回的差异说明用于台账记录，绝不静默修补。
    """
    from .reference import reference_rows

    expected = list(reference_rows(payload.lintels))
    problems: list[str] = []
    if len(expected) != len(relational_expanded):
        problems.append(
            f"展开行数不一致：底稿 {len(expected)} 行，关系表 {len(relational_expanded)} 行"
        )
    for index, (left, right) in enumerate(zip(expected, relational_expanded), 1):
        for key in ("lintel_pos", "lintel", "glyph_pos", "glyph",
                    "attempt_pos", "bit", "depth_um"):
            if left.get(key) != right.get(key):
                problems.append(
                    f"第 {index} 行字段 {key} 不一致：底稿 {left.get(key)!r}，关系表 {right.get(key)!r}"
                )
    return not problems, problems
