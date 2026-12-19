"""Celery worker: `celery -A app.worker worker --concurrency 2 --loglevel info`."""

import uuid

from celery import Celery

from app.core.config import get_settings

celery_app = Celery("studio", broker=get_settings().redis_url)
celery_app.conf.update(
    task_acks_late=True,  # a task lost with a crashed worker is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="studio.execution",
    broker_connection_retry_on_startup=True,
)


@celery_app.task(name="studio.run_pipeline")
def run_pipeline(task_id: str) -> None:
    from app.db.session import get_sessionmaker
    from app.execution.engine import PipelineRunner

    PipelineRunner(get_sessionmaker()).run(uuid.UUID(task_id))
