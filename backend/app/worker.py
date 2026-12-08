"""Celery worker configuration for int.ai background tasks."""

import ssl

# The OpenAI client imports its resource modules lazily on first use. The
# screening and re-score tasks make their first embeddings and chat calls from
# a thread pool, and two threads importing openai.resources.* at the same time
# deadlock on Python's per-module import locks (_DeadlockError, 2026-12-08:
# parsed resume fields were lost and re-scoring failed). Loading everything
# here, in the worker's main process before it forks, means no child ever
# imports under threads.
import openai.resources  # noqa: F401
from celery import Celery

from app.config import settings

# ---------------------------------------------------------------------------
# Celery application
# ---------------------------------------------------------------------------

redis_url = str(settings.REDIS_URL)

celery_app = Celery(
    "int_ai",
    broker=redis_url,
    backend=redis_url,
)

# SSL config for rediss:// (Upstash, etc.)
if redis_url.startswith("rediss://"):
    celery_app.conf.broker_use_ssl = {"ssl_cert_reqs": ssl.CERT_NONE}
    celery_app.conf.redis_backend_use_ssl = {"ssl_cert_reqs": ssl.CERT_NONE}

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_time_limit=600,  # 10 minutes max per task
)

# Auto-discover tasks in the app.tasks package
celery_app.autodiscover_tasks(["app.tasks"])
