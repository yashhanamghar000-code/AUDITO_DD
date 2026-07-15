import os
import traceback
import httpx

from celery_app import celery_app
from shared.db import SessionLocal
from shared import history

INGESTION_SERVICE_URL = os.getenv("INGESTION_SERVICE_URL", "http://ingestion:8002")
RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval:8003")

# Parsing (OCR especially) and embedding a large PDF can both take a while —
# generous timeouts here so a slow file doesn't get killed mid-task.
HTTP_TIMEOUT = httpx.Timeout(300.0)


@celery_app.task(bind=True, name="worker.tasks.process_document_task")
def process_document_task(self, file_path: str, file_name: str, user_id: str, session_id: str, file_id: str):
    try:
        self.update_state(state="PARSING", meta={"stage": "parsing_document"})

        if not os.path.exists(file_path):
            _update_status(file_id, "failed")
            return {
                "status": "failed",
                "detail": f"File not found on shared storage volume: {file_path}",
            }

        print(f"[Worker] Requesting parse from ingestion service for file_id={file_id}")

        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            parse_resp = client.post(
                f"{INGESTION_SERVICE_URL}/parse",
                json={
                    "file_path": file_path,
                    "file_name": file_name,
                    "user_id": user_id,
                    "session_id": session_id,
                    "file_id": file_id,
                },
            )
            parse_resp.raise_for_status()
            final_chunks = parse_resp.json()

        # Clean up the shared temp file now that ingestion has read it.
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
                print(f"[Worker] Cleaned up temporary file: {file_path}")
        except Exception as cleanup_error:
            print(f"Warning: Failed to delete temporary file {file_path}: {cleanup_error}")

        if not final_chunks:
            _update_status(file_id, "failed")
            return {
                "status": "failed",
                "detail": "Extraction failed: no content could be mapped.",
            }

        self.update_state(state="EMBEDDING", meta={"stage": "embedding_and_indexing"})

        print(f"[Worker] Requesting ingest from retrieval service for file_id={file_id}")

        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            ingest_resp = client.post(
                f"{RETRIEVAL_SERVICE_URL}/ingest",
                json={"chunks": final_chunks, "user_id": user_id, "session_id": session_id},
            )
            ingest_resp.raise_for_status()
            ingest_result = ingest_resp.json()

        if not ingest_result.get("success"):
            _update_status(file_id, "failed")
            return {"status": "failed", "detail": "Vector store ingestion failed."}

        total_chunks = ingest_result.get("chunks_indexed", len(final_chunks))
        _update_status(file_id, "indexed", total_chunks)

        return {
            "status": "success",
            "total_chunks_indexed": total_chunks,
            "file_name": file_name,
            "file_id": file_id,
        }

    except Exception as e:
        traceback.print_exc()
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass
        try:
            _update_status(file_id, "failed")
        except Exception:
            pass
        return {"status": "failed", "detail": str(e)}


def _update_status(file_id: str, status: str, total_chunks_indexed: int = 0) -> None:
    """The Celery worker is a separate process — no request-scoped DB
    session to reuse, so we open and close a short-lived one directly."""
    db = SessionLocal()
    try:
        history.update_file_status(db, int(file_id), status, total_chunks_indexed)
    finally:
        db.close()
