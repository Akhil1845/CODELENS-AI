"""Celery application configuration for background analysis and indexing jobs."""

from __future__ import annotations

from celery import Celery

from backend.app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "codelens_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["backend.app.jobs.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    broker_connection_retry=False,
    broker_connection_retry_on_startup=False,
    broker_transport_options={
        "socket_connect_timeout": 1.0,
        "socket_timeout": 1.0,
        "max_retries": 0,
    },
)
