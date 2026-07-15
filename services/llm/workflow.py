from typing import List, TypedDict, Annotated
from operator import add

import httpx
from langgraph.graph import StateGraph, START, END
from langchain_core.documents import Document

from config import TOP_K_PER_QUERY, FINAL_DOCS_PER_QUERY, MAX_TOTAL_CONTEXT_DOCS, RETRIEVAL_SERVICE_URL
from generator import decompose_query, generate_answer


class AgentState(TypedDict):
    query: str
    user_id: str
    session_id: str
    chat_history: Annotated[list, add]
    sub_queries: List[str]
    retrieved_docs: List[Document]
    response: str
    follow_up_questions: List[str]
    citations: List[dict]
    selected_file_ids: List[str]


def _search_retrieval_service(sub_q: str, user_id: str, session_id: str, file_ids: List[str] | None) -> List[Document]:
    """Calls the retrieval service's /search endpoint, which already does
    hybrid search + cross-encoder reranking server-side."""
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            f"{RETRIEVAL_SERVICE_URL}/search",
            json={
                "query": sub_q,
                "user_id": user_id,
                "session_id": session_id,
                "top_k": TOP_K_PER_QUERY,
                "top_n": FINAL_DOCS_PER_QUERY,
                "file_ids": file_ids,
            },
        )
        resp.raise_for_status()
        return [Document(page_content=d["page_content"], metadata=d["metadata"]) for d in resp.json()]


def decompose_node(state: AgentState):
    print(f"\n[Workflow] Stage 0: Decomposing query for User: {state['user_id']}...")
    sub_queries = decompose_query(state["query"], state["chat_history"])
    print(f"   -> Sub-Queries Generated: {sub_queries}")
    return {"sub_queries": sub_queries}


def build_workflow():
    def retrieve_node(state: AgentState):
        print(f"[Workflow] Stage 1: Executing multi-doc hybrid search loop (via retrieval service)...")
        # Grouped by source document, not a flat list — this is what lets us
        # guarantee every document represented in this session gets a fair
        # shot at the final context, instead of whichever sub-query happened
        # to run first taking every slot.
        docs_by_source: dict = {}
        seen = set()

        selected_file_ids = state.get("selected_file_ids") or None

        for sub_q in state["sub_queries"]:
            verified = _search_retrieval_service(sub_q, state["user_id"], state["session_id"], selected_file_ids)

            for doc in verified:
                key = (doc.metadata.get("source"), doc.metadata.get("page"), doc.page_content[:80])
                if key not in seen:
                    seen.add(key)
                    src = doc.metadata.get("source", "unknown")
                    docs_by_source.setdefault(src, []).append(doc)

        # Round-robin across sources (one doc from each source per round) —
        # avoids a comparative query ("compare Tata and Mahindra") losing
        # one company's chunks entirely to truncation.
        all_final_docs = []
        sources = list(docs_by_source.keys())
        idx = 0
        while any(docs_by_source.values()):
            src = sources[idx % len(sources)]
            if docs_by_source[src]:
                all_final_docs.append(docs_by_source[src].pop(0))
            idx += 1
            if idx > 10000:  # safety valve, should never trigger
                break

        all_final_docs = all_final_docs[:MAX_TOTAL_CONTEXT_DOCS]
        if all_final_docs:
            print(f"   -> Context Pipeline Ready. Top Segment Match: {all_final_docs[0].metadata.get('source')}, Page {all_final_docs[0].metadata.get('page')}\n")
        return {"retrieved_docs": all_final_docs}

    def generate_node(state: AgentState):
        if not state["retrieved_docs"]:
            return {
                "response": "Data could not be localized within any current report segments.",
                "chat_history": [],
                "follow_up_questions": [],
                "citations": [],
            }

        context_blocks = []
        for i, d in enumerate(state["retrieved_docs"], start=1):
            context_blocks.append(f"[CHUNK {i} | Source: {d.metadata.get('source')} | Page: {d.metadata.get('page')}]\n{d.page_content}")

        citations = []
        seen_citation_keys = set()
        for d in state["retrieved_docs"]:
            key = (d.metadata.get("source"), d.metadata.get("page"))
            if key not in seen_citation_keys:
                seen_citation_keys.add(key)
                citations.append({"source": d.metadata.get("source"), "page": d.metadata.get("page")})
            if len(citations) >= 3:
                break

        answer_text, follow_up_questions = generate_answer(state["query"], context_blocks)

        return {
            "response": answer_text,
            "chat_history": [f"User: {state['query']}", f"Bot: {answer_text}"],
            "follow_up_questions": follow_up_questions,
            "citations": citations,
        }

    workflow = StateGraph(AgentState)
    workflow.add_node("decompose", decompose_node)
    workflow.add_node("retrieve", retrieve_node)
    workflow.add_node("generate", generate_node)

    workflow.add_edge(START, "decompose")
    workflow.add_edge("decompose", "retrieve")
    workflow.add_edge("retrieve", "generate")
    workflow.add_edge("generate", END)

    return workflow.compile()
