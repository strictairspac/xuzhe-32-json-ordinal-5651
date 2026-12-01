from sqlalchemy import Engine

from .inputs import Payload
from .inspection import evaluate
from .reference import reference_rows
from .shredder import expand


def compute(payload: Payload, db: Engine):
    expanded = expand(db, payload.lintels)
    assert expanded == list(reference_rows(payload.lintels)), "MySQL relisted different nested row positions"
    reviewed = evaluate(expanded, payload.min_depth_um)
    return {"expanded": expanded, "reviewed": reviewed, "ready": all(row["status"] == "ready" for row in reviewed)}
