from celery import Celery

from app.config.settings import settings

celery_app = Celery(
    "rag",
    broker=f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}",
    backend=f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}",
    include=["app.celery_worker.celery_tasks"],
)

celery_app.conf.beat_scheduler = 'redbeat.RedBeatScheduler'
celery_app.conf.redbeat_redis_url = f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}"

celery_app.conf.task_routes = {
    "app.celery_worker.celery_tasks.pdf_embedded_process": {"queue": "pdf_embedded_process"}
}

celery_app.conf.update(
    result_extended=True,
    task_track_started=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    worker_concurrency=settings.MAX_WORKER,
    database_create_tables=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={
        'visibility_timeout': 14400
    },
)


celery_app.conf.timezone = 'UTC'