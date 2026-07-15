import traceback
import os
import uuid

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from celery.result import AsyncResult
from langchain_core.documents import Document

from shared.db import get_db, Base, engine
from shared import models  # noqa: F401
from shared.security import get_current_user
from shared.models import User
from shared import history

from parser import parse_uploaded_file
from celery_client import celery_client, enqueue_process_document

app = FastAPI(title="AUDITO Ingestion Service")

Base.metadata.create_all(bind=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

TEMP_UPLOAD_DIR = "./temp_uploads"
os.makedirs(TEMP_UPLOAD_DIR, exist_ok=True)


@app.get("/")
async def health_check():
    return {"status": "ingestion service active"}


# =====================================================
# INTERNAL: called by services/worker's Celery task, NOT the frontend.
# Takes a file already sitting on the shared temp_uploads volume and
# returns parsed+chunked Document data as JSON.
# =====================================================

class ParseRequest(BaseModel):
    file_path: str
    file_name: str
    user_id: str
    session_id: str
    file_id: str


class ChunkOut(BaseModel):
    page_content: str
    metadata: dict


@app.post("/parse", response_model=list[ChunkOut])
async def parse_document(payload: ParseRequest):
    chunks = parse_uploaded_file(
        file_path=payload.file_path,
        file_name=payload.file_name,
        user_id=payload.user_id,
        session_id=payload.session_id,
        file_id=payload.file_id,
    )
    return [ChunkOut(page_content=c.page_content, metadata=c.metadata) for c in chunks]


# =====================================================
# PUBLIC: called by the frontend, protected by JWT like every other
# user-facing endpoint.
# =====================================================

@app.post("/api/upload")
async def upload_document(
    session_id: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Stages incoming payloads to a shared disk volume (also mounted into
    services/worker) before enqueuing a Celery task by name. This service
    never imports worker code — it just knows the task name and argument
    order (see celery_client.py).
    """
    user_id = str(current_user.id)
    try:
        print("\n==============================")
        print("UPLOAD REQUEST RECEIVED")
        print("==============================")
        print("User:", user_id)
        print("Session:", session_id)
        print("File:", file.filename)

        unique_prefix = uuid.uuid4().hex
        safe_filename = f"{unique_prefix}_{file.filename}"
        local_file_path = os.path.join(TEMP_UPLOAD_DIR, safe_filename)

        file_has_content = False
        with open(local_file_path, "wb") as buffer:
            while chunk := await file.read(65536):
                file_has_content = True
                buffer.write(chunk)

        if not file_has_content:
            if os.path.exists(local_file_path):
                os.remove(local_file_path)
            raise HTTPException(status_code=422, detail="Uploaded file is empty.")

        file_record = history.create_pending_file(db, current_user.id, session_id, file.filename)
        file_id = str(file_record.id)

        task = enqueue_process_document(
            local_file_path,
            file.filename,
            user_id,
            session_id,
            file_id,
        )

        print(f"Enqueued Celery task: {task.id} (file_id={file_id})\n")

        return {
            "status": "queued",
            "task_id": task.id,
            "file_id": file_id,
        }

    except HTTPException:
        raise
    except Exception as e:
        print("\nUPLOAD FAILED")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/upload/status/{task_id}")
async def upload_status(task_id: str, current_user: User = Depends(get_current_user)):
    result = AsyncResult(task_id, app=celery_client)

    if result.state == "PENDING":
        return {"state": "PENDING", "detail": "Task not found or not yet started."}

    if result.state in ("PARSING", "EMBEDDING"):
        return {"state": result.state, "detail": (result.info or {}).get("stage")}

    if result.state == "SUCCESS":
        payload = result.result or {}
        return {"state": "SUCCESS", **payload}

    if result.state == "FAILURE":
        return {"state": "FAILURE", "detail": str(result.info)}

    return {"state": result.state}


@app.get("/api/conversations/{session_id}/files")
async def list_conversation_files(
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"files": history.list_files_for_conversation(db, current_user.id, session_id)}


# =====================================================
# SINGLE DOCUMENT DELETE — calls the retrieval service over HTTP to purge
# vectors, then deletes the Postgres row. Order matters: if vector cleanup
# fails, we do NOT delete the Postgres row, otherwise the file vanishes
# from the UI while its chunks stay orphaned in Qdrant/BM25 forever.
# =====================================================

import httpx

RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval:8003")


@app.delete("/api/documents/{file_id}")
async def delete_document(
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_id = str(current_user.id)

    try:
        file_id_int = int(file_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid file id.")

    owned_file = history.get_file(db, current_user.id, file_id_int)
    if not owned_file:
        raise HTTPException(status_code=404, detail="File not found.")

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.delete(f"{RETRIEVAL_SERVICE_URL}/file/{user_id}/{file_id}")
            resp.raise_for_status()
    except Exception as e:
        print(f"[Delete] Failed to purge vectors for file_id={file_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Could not fully remove this file's data. Please try again.",
        )

    deleted = history.delete_file_record(db, current_user.id, file_id_int)
    if not deleted:
        raise HTTPException(status_code=404, detail="File not found.")

    return {
        "status": "success",
        "detail": f"'{deleted['file_name']}' removed.",
        "file_id": file_id,
        "session_id": deleted["session_id"],
    }
