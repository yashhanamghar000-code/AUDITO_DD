import uuid
from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance, VectorParams, PointStruct, Filter, FieldCondition, MatchValue, MatchAny, PayloadSchemaType, SearchParams
)
from qdrant_client.http.exceptions import UnexpectedResponse

from config import QDRANT_URL, QDRANT_API_KEY, QDRANT_COLLECTION_NAME as COLLECTION_NAME

EMBEDDING_DIM = 384  # matches BAAI/bge-small-en-v1.5

client = QdrantClient(
    url=QDRANT_URL,
    api_key=QDRANT_API_KEY,
    timeout=60.0,  # Raises the read threshold from 5 seconds to 60 seconds
)


def ensure_collection():
    existing = [c.name for c in client.get_collections().collections]
    if COLLECTION_NAME not in existing:
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
        )
    _ensure_payload_indexes()


def _ensure_payload_indexes():
    """
    Newer Qdrant server versions require an explicit payload index on any
    field used in a filter (e.g. user_id, session_id) — otherwise filtered
    search fails with 'Index required but not found'. This is idempotent.
    """
    for field_name in ("user_id", "session_id", "file_id"):
        try:
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name=field_name,
                field_schema=PayloadSchemaType.KEYWORD,
            )
        except UnexpectedResponse:
            pass  # index already exists
        except Exception as e:
            print(f"[Qdrant] Warning: could not ensure index on '{field_name}': {e}")


ensure_collection()


def upsert_chunks(texts, vectors, metadatas, user_id: str, session_id: str, batch_size: int = 100):
    points = []
    for i, (text, vector, meta) in enumerate(zip(texts, vectors, metadatas)):
        payload = {"text": text, "user_id": user_id, "session_id": session_id, **meta}
        points.append(
            PointStruct(
                id=str(uuid.uuid4()),  # Qdrant requires UUID or int point IDs
                vector=vector,
                payload=payload,
            )
        )
    # Sent in batches, not one request for the whole file — a 971-chunk
    # upsert as a single call is exactly what timed out earlier on a large
    # report. Batches of 100 stay comfortably within the client's timeout.
    for i in range(0, len(points), batch_size):
        client.upsert(collection_name=COLLECTION_NAME, points=points[i:i + batch_size])


def search(query_vector, user_id: str, top_k: int = 5, file_ids: list[str] | None = None):
    must = [FieldCondition(key="user_id", match=MatchValue(value=user_id))]
    if file_ids:
        must.append(FieldCondition(key="file_id", match=MatchAny(any=[str(f) for f in file_ids])))
    qfilter = Filter(must=must)

    # BUG FIX (kept from original): force an exact scan when a file_id
    # filter narrows the pool, since Qdrant's default HNSW walk can finish
    # before reaching a node that satisfies a narrow filter, silently
    # returning few/zero points even though the data is indexed correctly.
    search_params = SearchParams(exact=True) if file_ids else None

    response = client.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vector,
        query_filter=qfilter,
        limit=top_k,
        search_params=search_params,
    )
    return response.points


def delete_session_data(user_id: str, session_id: str):
    """'Clear' operation — wipes only this user+session's vectors."""
    qfilter = Filter(
        must=[
            FieldCondition(key="user_id", match=MatchValue(value=user_id)),
            FieldCondition(key="session_id", match=MatchValue(value=session_id)),
        ]
    )
    client.delete(collection_name=COLLECTION_NAME, points_selector=qfilter, wait=True)


def delete_file_data(user_id: str, file_id: str):
    """Wipes only the vectors belonging to ONE uploaded file."""
    qfilter = Filter(
        must=[
            FieldCondition(key="user_id", match=MatchValue(value=user_id)),
            FieldCondition(key="file_id", match=MatchValue(value=file_id)),
        ]
    )
    client.delete(collection_name=COLLECTION_NAME, points_selector=qfilter, wait=True)
