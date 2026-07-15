"""
Retrieval service — INTERNAL ONLY. Not published to the host in
docker-compose.yml, not meant to be called directly by the frontend.
Called by:
  - services/worker  (POST /ingest, after parsing a document)
  - services/llm     (POST /search, during the retrieve step of chat)

Because this never sees a frontend request directly, it does NOT verify
JWTs itself — it trusts user_id/session_id/file_ids as passed in by the
caller, the same way the original monolith's MultiUserRetriever did.
Docker's internal network means nothing outside this compose project can
reach it; if you ever expose this service's port to the internet, add
JWT verification here too (see shared/security.py).
"""
from typing import List, Optional
from fastapi import FastAPI
from pydantic import BaseModel
from langchain_core.documents import Document

from retriever import MultiUserRetriever

app = FastAPI(title="AUDITO Retrieval Service")


@app.get("/")
async def health_check():
    return {"status": "retrieval service active"}


class ChunkIn(BaseModel):
    page_content: str
    metadata: dict


class IngestRequest(BaseModel):
    chunks: List[ChunkIn]
    user_id: str
    session_id: str


@app.post("/ingest")
async def ingest(payload: IngestRequest):
    docs = [Document(page_content=c.page_content, metadata=c.metadata) for c in payload.chunks]
    success = MultiUserRetriever.ingest_documents(docs, payload.user_id, payload.session_id)
    return {"success": success, "chunks_indexed": len(docs) if success else 0}


class SearchRequest(BaseModel):
    query: str
    user_id: str
    session_id: Optional[str] = None
    top_k: int = 15
    top_n: int = 6
    file_ids: Optional[List[str]] = None


class DocOut(BaseModel):
    page_content: str
    metadata: dict


@app.post("/search", response_model=List[DocOut])
async def search(payload: SearchRequest):
    docs = MultiUserRetriever.retrieve_and_rerank(
        query=payload.query,
        user_id=payload.user_id,
        session_id=payload.session_id,
        top_k=payload.top_k,
        top_n=payload.top_n,
        file_ids=payload.file_ids,
    )
    return [DocOut(page_content=d.page_content, metadata=d.metadata) for d in docs]


@app.delete("/session/{user_id}/{session_id}")
async def clear_session(user_id: str, session_id: str):
    MultiUserRetriever.clear_session(user_id, session_id)
    return {"status": "success"}


@app.delete("/file/{user_id}/{file_id}")
async def remove_file(user_id: str, file_id: str):
    MultiUserRetriever.remove_file(user_id, file_id)
    return {"status": "success"}
