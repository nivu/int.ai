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

# Redis is reached through Railway's public TCP proxy, which drops idle
# connections without telling either side. Without a socket timeout the
# worker's blocking BRPOP on a dropped connection waits forever and the worker
# goes silent while its process stays up (2026-10-19 and 2026-12-09: no
# screening for hours, no error logged). A socket timeout turns the dead
# connection into an error kombu recovers from, keepalive and the health check
# catch it earlier, and the API's task publishing gets the same protection.
REDIS_SOCKET_TIMEOUT_SECONDS = 30
REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS = 10
REDIS_HEALTH_CHECK_INTERVAL_SECONDS = 30

broker_transport_options = {
    "socket_timeout": REDIS_SOCKET_TIMEOUT_SECONDS,
    "socket_connect_timeout": REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS,
    "socket_keepalive": True,
    "retry_on_timeout": True,
    "health_check_interval": REDIS_HEALTH_CHECK_INTERVAL_SECONDS,
}

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_time_limit=600,  # 10 minutes max per task
    broker_transport_options=broker_transport_options,
    broker_connection_retry_on_startup=True,
    redis_socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
    redis_socket_connect_timeout=REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS,
    redis_socket_keepalive=True,
    redis_retry_on_timeout=True,
    redis_backend_health_check_interval=REDIS_HEALTH_CHECK_INTERVAL_SECONDS,
)

# Auto-discover tasks in the app.tasks package
celery_app.autodiscover_tasks(["app.tasks"])
