import os
from dotenv import load_dotenv

load_dotenv()

BM25_CACHE_DIR = "bm25_cache"
os.makedirs(BM25_CACHE_DIR, exist_ok=True)

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
QDRANT_COLLECTION_NAME = os.getenv("QDRANT_COLLECTION_NAME", "audito_documents")

# Defaults for /search when the caller doesn't specify — the llm service
# normally passes its own values (see services/llm), these just keep the
# endpoint usable standalone (e.g. via curl, during development).
DEFAULT_TOP_K = 15
DEFAULT_TOP_N = 6
