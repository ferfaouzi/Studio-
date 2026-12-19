import threading
from collections.abc import Callable

from app.core.config import get_settings


def celery_dispatch(task_id) -> None:
    from app.worker import run_pipeline

    run_pipeline.delay(str(task_id))


def inline_dispatch(task_id) -> None:
    """Development mode without a worker: run in a background thread of the API process."""
    from app.db.session import get_sessionmaker
    from app.execution.engine import PipelineRunner

    threading.Thread(
        target=PipelineRunner(get_sessionmaker()).run, args=(task_id,), daemon=True
    ).start()


def get_dispatcher() -> Callable:
    return inline_dispatch if get_settings().execution_inline else celery_dispatch
