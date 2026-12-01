import logging
import signal
import threading

from src.database import cache, worker_key
from src.repositories.migrations import queue_pending
from src.services.execution import execute_next
from src.services.migration import run_next_migration


logger = logging.getLogger(__name__)


def main():
    stopping = threading.Event()

    def stop(_signal, _frame):
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def heartbeat():
        while not stopping.is_set():
            try:
                cache.set(worker_key, "online", ex=12)
            except Exception:
                logger.exception("Heartbeat unavailable")
            stopping.wait(2)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        while not stopping.is_set():
            try:
                # 先把仍用旧存法、且未建台账的批次排进迁移队列（幂等）
                queue_pending("system")
                # 迁移与复核互不阻塞：一边逐批搬运，一边照常处理刻工交版
                active = run_next_migration() or execute_next()
            except Exception:
                logger.exception("Retrying execution loop after service error")
                active = False
            if not active:
                stopping.wait(0.35)
    finally:
        thread.join(timeout=3)
        try:
            cache.delete(worker_key)
        except Exception:
            logger.exception("Heartbeat will expire automatically")


if __name__ == "__main__":
    main()
