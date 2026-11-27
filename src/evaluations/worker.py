import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from django.conf import settings
from django.db import close_old_connections

logger = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=max(1, settings.EVALUATION_MAX_CONCURRENT_JOBS),
                thread_name_prefix="evaluation",
            )
        return _executor


def enqueue(evaluation_id: UUID) -> None:
    """Dispatch an evaluation to the in-process worker pool."""
    _get_executor().submit(_process, evaluation_id)


def _process(evaluation_id: UUID) -> None:
    close_old_connections()
    try:
        from .services import EvaluationService

        EvaluationService.process(evaluation_id)
    except Exception:
        logger.exception("Unhandled error processing evaluation %s", evaluation_id)
    finally:
        close_old_connections()
