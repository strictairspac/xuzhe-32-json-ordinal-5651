import logging

from src.constants import Storage
from src.database import engine
from src.domain.engine import compute
from src.domain.inputs import Payload
from src.encoding import canonical
from src.repositories.relational_payload import payload_from_source
from src.repositories.runs import claim_next, finish
from src.repositories.sources import read_relational_rows


logger = logging.getLogger(__name__)


def execute_next() -> bool:
    claimed = claim_next()
    if claimed is None:
        return False
    run_id, claim, actor, source = claimed
    try:
        # 始终按入队时认下的底稿计算；批次中途切换存法不影响本复核
        if source["storage"] == Storage.LEGACY:
            payload = Payload.model_validate(source["legacy_payload"])
            evidence = compute(payload, engine)
        else:
            payload = payload_from_source(source["id"])
            evidence = compute(
                payload, engine, relational_rows=read_relational_rows(source["id"])
            )
        canonical(evidence)
    except Exception:
        logger.exception("Domain calculation failed for run %s", run_id)
        finish(run_id, claim, actor, error="Business calculation failed. See worker logs.")
    else:
        if not finish(run_id, claim, actor, evidence=evidence):
            logger.warning("Ignoring result for expired claim on %s", run_id)
    return True
