from typing import List
from langchain_core.documents import Document

from ocr.engine import ocr_image_file


def parse_image_ocr(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str) -> List[Document]:
    try:
        text = ocr_image_file(file_path)
    except Exception as e:
        print(f"OCR execution failed on image file: {e}")
        text = ""

    return [Document(
        page_content=f"ATTENTION LLM: IMAGE FILE: '{file_name}'\n[System Note: Text extracted via OCR]\n" + text,
        metadata={"source": file_name, "page": 1, "is_image": True, "user_id": user_id, "session_id": session_id, "file_id": file_id},
    )]
