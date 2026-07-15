from typing import List
from langchain_core.documents import Document


def parse_text_file(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str) -> List[Document]:
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    return [Document(
        page_content=f"ATTENTION LLM: FILE: '{file_name}'\n" + content,
        metadata={"source": file_name, "page": 1, "user_id": user_id, "session_id": session_id, "file_id": file_id},
    )]
