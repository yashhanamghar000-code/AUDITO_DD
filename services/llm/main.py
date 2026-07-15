import os
import traceback

import httpx
from fastapi import FastAPI, HTTPException, Depends, Form
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from shared.db import get_db, Base, engine
from shared import models  # noqa: F401
from shared.security import get_current_user
from shared.models import User
from shared import history

from workflow import build_workflow

app = FastAPI(title="AUDITO LLM/Chat Service")

Base.metadata.create_all(bind=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

print("[System] Compiling Multi-Tenant LangGraph Workflow Architecture...")
rag_agent_executor = build_workflow()
print("[System] LangGraph Workflow Compiled successfully.")

RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval:8003")


@app.get("/")
async def health_check():
    return {"status": "llm service active"}


@app.get("/api/conversations")
async def list_conversations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"conversations": history.list_conversations(db, current_user.id)}


@app.get("/api/chat/history/{user_id}/{session_id}")
async def get_chat_history(
    user_id: str,
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if str(current_user.id) != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to view this history.")

    return {"history": history.get_history(db, current_user.id, session_id)}


@app.post("/api/chat")
async def secure_chat(
    query: str = Form(...),
    session_id: str = Form(...),
    file_ids: str = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_id = str(current_user.id)
    try:
        print("\n==============================")
        print("CHAT REQUEST RECEIVED")
        print("==============================")
        print("User:", user_id)
        print("Session:", session_id)
        print("Question:", query)

        selected_file_ids = [f.strip() for f in file_ids.split(",") if f.strip()] if file_ids else []
        if selected_file_ids:
            print("Restricted to file_ids:", selected_file_ids)

        initial_state = {
            "query": query,
            "user_id": user_id,
            "session_id": session_id,
            "selected_file_ids": selected_file_ids,
            "chat_history": [],
            "sub_queries": [],
            "retrieved_docs": [],
            "response": "",
            "follow_up_questions": [],
            "citations": [],
        }

        print("STEP 1 - Running LangGraph")
        final_output = rag_agent_executor.invoke(initial_state)
        print("LangGraph Finished")

        response_text = final_output.get("response", "No answer generated.")

        print("Generated Response:")
        print(response_text[:300])

        history.save_chat_turn(db, current_user.id, session_id, query, response_text)

        print("CHAT SUCCESS\n")

        return {
            "status": "success",
            "response": response_text,
            "sub_queries_used": final_output.get("sub_queries", []),
            "follow_up_questions": final_output.get("follow_up_questions", []),
            "citations": final_output.get("citations", []),
        }

    except Exception as e:
        print("\nCHAT FAILED")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"LLM Orchestration Error: {str(e)}")


@app.delete("/api/session/{session_id}")
async def clear_session(
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_id = str(current_user.id)

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.delete(f"{RETRIEVAL_SERVICE_URL}/session/{user_id}/{session_id}")
            resp.raise_for_status()
    except Exception as e:
        print(f"[ClearSession] Failed to purge vectors for session={session_id}: {e}")
        raise HTTPException(status_code=500, detail="Could not fully clear this session's data. Please try again.")

    history.delete_conversation(db, current_user.id, session_id)

    return {"status": "success", "detail": f"Session {session_id} cleared for user {user_id}."}
