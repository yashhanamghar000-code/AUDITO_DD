"""Cross-encoder reranker, loaded once at process start and reused across
every /search request this service handles."""
from sentence_transformers import CrossEncoder

print("[Retrieval] Loading CrossEncoder reranker...")
reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
print("[Retrieval] Reranker ready.")
