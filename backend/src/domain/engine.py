from sqlalchemy import Engine

from .inputs import Payload
from .inspection import evaluate
from .reference import reference_rows
from .relational import expand_relational
from .shredder import expand


def compute(payload: Payload, db: Engine, relational_rows=None):
    """按复核绑定的底稿存法计算交版证据。

    旧存法：MySQL JSON_TABLE 展开，并与 Python 基准逐行断言一致；
    新存法：直接从关系化序位行还原展开序列（空位占位规则相同）。
    两条路径产出同构证据，零刻深与未测始终按不同值处理。
    """
    if relational_rows is None:
        expanded = expand(db, payload.lintels)
        assert expanded == list(reference_rows(payload.lintels)), \
            "MySQL relisted different nested row positions"
    else:
        lintels, glyphs, attempts = relational_rows
        expanded = expand_relational(lintels, glyphs, attempts)
        assert expanded == list(reference_rows(payload.lintels)), \
            "Relational rows reconstructed different nested row positions"
    reviewed = evaluate(expanded, payload.min_depth_um)
    return {"expanded": expanded, "reviewed": reviewed, "ready": all(row["status"] == "ready" for row in reviewed)}
