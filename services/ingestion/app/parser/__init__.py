import os
from typing import List
from langchain_core.documents import Document

from parser.pdf_parser import parse_pdf
from parser.docx_parser import parse_docx
from parser.text_parser import parse_text_file
from parser.image_parser import parse_image_ocr
from chunking.chunker import chunk_documents


def parse_uploaded_file(
    file_path: str,
    file_name: str,
    user_id: str,
    session_id: str,
    file_id: str,
) -> List[Document]:
    """
    Main entry point, called by main.py's /parse endpoint. Dispatches to the
    right format-specific parser, then chunks the result.
    """
    ext = os.path.splitext(file_name)[1].lower()
    print(f"\n[Parser Gateway] User: {user_id} | Session: {session_id} | File: {file_id} | Processing: {file_name}")

    if ext == ".pdf":
        documents = parse_pdf(file_path, file_name, user_id, session_id, file_id)
    elif ext in [".docx", ".doc"]:
        documents = parse_docx(file_path, file_name, user_id, session_id, file_id)
    elif ext in [".txt", ".csv", ".md"]:
        documents = parse_text_file(file_path, file_name, user_id, session_id, file_id)
    elif ext in [".png", ".jpg", ".jpeg", ".tiff"]:
        documents = parse_image_ocr(file_path, file_name, user_id, session_id, file_id)
    else:
        print(f"Unsupported file format: {ext}")
        return []

    if not documents:
        print("No text could be extracted from the file.")
        return []

    return chunk_documents(documents, file_name, user_id, session_id)
