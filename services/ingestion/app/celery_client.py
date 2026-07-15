"""
The ingestion service only PRODUCES Celery tasks (enqueues them onto
Redis) — it never executes them. services/worker is the actual consumer
and owns the real task definition. Using send_task() by name means this
service doesn't need to import worker code at all, just agree on the
task name and argument order.
"""
import os
from celery import Celery
from dotenv import load_dotenv

load_dotenv()

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

celery_client = Celery("audito_ingestion_producer", broker=REDIS_URL, backend=REDIS_URL)
celery_client.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=3600,
)

PROCESS_DOCUMENT_TASK_NAME = "worker.tasks.process_document_task"


def enqueue_process_document(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str):
    return celery_client.send_task(
        PROCESS_DOCUMENT_TASK_NAME,
        args=[file_path, file_name, user_id, session_id, file_id],
    )
