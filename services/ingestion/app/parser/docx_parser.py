from typing import List
from langchain_core.documents import Document
import docx


def parse_docx(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str) -> List[Document]:
    doc = docx.Document(file_path)
    full_text = [para.text for para in doc.paragraphs if para.text.strip()]
    content = "\n".join(full_text)

    return [Document(
        page_content=f"ATTENTION LLM: FILE: '{file_name}'\n" + content,
        metadata={"source": file_name, "page": 1, "user_id": user_id, "session_id": session_id, "file_id": file_id},
    )]
