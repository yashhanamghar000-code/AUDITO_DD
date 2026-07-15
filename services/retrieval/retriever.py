import os
import pickle
from typing import List
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document

import config
import qdrant as qdrant_store
from reranker import reranker

BM25_CACHE_DIR = config.BM25_CACHE_DIR
os.makedirs(BM25_CACHE_DIR, exist_ok=True)

print("[Retrieval] Booting Embedding Model... (This might take a moment on first run)")
embeddings = HuggingFaceEmbeddings(model_name=config.EMBEDDING_MODEL)
print("[Retrieval] Embedding Engine Active.")


class MultiUserRetriever:

    @staticmethod
    def ingest_documents(chunks: List[Document], user_id: str, session_id: str) -> bool:
        if not chunks:
            return False

        texts = [doc.page_content for doc in chunks]
        metadatas = [doc.metadata for doc in chunks]
        vectors = embeddings.embed_documents(texts)

        qdrant_store.upsert_chunks(texts, vectors, metadatas, user_id, session_id)

        # BM25 sparse index — one cache per user, merged across every chat
        # that user has ever uploaded into, not one file per session.
        user_bm25_path = os.path.join(BM25_CACHE_DIR, f"bm25_{user_id}.pkl")
        existing_docs: List[Document] = []
        if os.path.exists(user_bm25_path):
            try:
                with open(user_bm25_path, "rb") as f:
                    existing_retriever = pickle.load(f)
                    existing_docs = list(existing_retriever.docs)
            except Exception as e:
                print(f"[BM25] Could not load existing user-wide cache, rebuilding fresh: {e}")

        combined_docs = existing_docs + chunks
        bm25_retriever = BM25Retriever.from_documents(combined_docs)
        with open(user_bm25_path, "wb") as f:
            pickle.dump(bm25_retriever, f)

        print(f"[DEBUG] Ingested {len(chunks)} chunks for user={user_id} session={session_id} "
              f"(user-wide BM25 index now has {len(combined_docs)} total chunks)")
        return True

    @staticmethod
    def hybrid_search(query: str, user_id: str, session_id: str = None, top_k: int = 5, file_ids: List[str] = None) -> List[Document]:
        query_vector = embeddings.embed_query(query)
        qdrant_hits = qdrant_store.search(query_vector, user_id, top_k=top_k, file_ids=file_ids)
        dense_results = [
            Document(page_content=hit.payload.get("text", ""), metadata=hit.payload)
            for hit in qdrant_hits
        ]

        sparse_results = []
        user_bm25_path = os.path.join(BM25_CACHE_DIR, f"bm25_{user_id}.pkl")
        if os.path.exists(user_bm25_path):
            with open(user_bm25_path, "rb") as f:
                bm25_retriever = pickle.load(f)
                raw_sparse = bm25_retriever.invoke(query)
                if file_ids:
                    wanted = {str(f) for f in file_ids}
                    raw_sparse = [d for d in raw_sparse if str(d.metadata.get("file_id")) in wanted]
                sparse_results = raw_sparse[:top_k]

        seen_contents = set()
        combined_results = []
        for doc in (dense_results + sparse_results):
            if doc.page_content not in seen_contents:
                seen_contents.add(doc.page_content)
                combined_results.append(doc)

        return combined_results

    @staticmethod
    def retrieve_and_rerank(query: str, user_id: str, session_id: str = None, top_k: int = 5, top_n: int = 3, file_ids: List[str] = None) -> List[Document]:
        candidate_docs = MultiUserRetriever.hybrid_search(query, user_id, session_id, top_k, file_ids=file_ids)
        if not candidate_docs:
            return []

        pairs = [[query, doc.page_content] for doc in candidate_docs]
        rerank_scores = reranker.predict(pairs)
        scored_docs = sorted(zip(rerank_scores, candidate_docs), key=lambda x: x[0], reverse=True)
        return [doc for score, doc in scored_docs[:top_n]]

    @staticmethod
    def clear_session(user_id: str, session_id: str) -> None:
        """
        KNOWN LIMITATION (carried over from the monolith): the user-wide
        BM25 cache is additively merged on ingest, not rebuilt from Qdrant
        on delete — so chunks from a cleared session may still surface via
        BM25 until that user's next upload rebuilds the cache from scratch.
        """
        qdrant_store.delete_session_data(user_id, session_id)

    @staticmethod
    def remove_file(user_id: str, file_id: str) -> None:
        qdrant_store.delete_file_data(user_id, file_id)

        user_bm25_path = os.path.join(BM25_CACHE_DIR, f"bm25_{user_id}.pkl")
        if not os.path.exists(user_bm25_path):
            return

        with open(user_bm25_path, "rb") as f:
            bm25_retriever = pickle.load(f)

        remaining_docs = [d for d in bm25_retriever.docs if d.metadata.get("file_id") != file_id]

        if remaining_docs:
            new_retriever = BM25Retriever.from_documents(remaining_docs)
            with open(user_bm25_path, "wb") as f:
                pickle.dump(new_retriever, f)
        else:
            os.remove(user_bm25_path)
