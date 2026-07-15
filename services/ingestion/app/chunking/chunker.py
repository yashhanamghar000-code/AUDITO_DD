import os
from typing import List
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

SAFE_PAGE_CHAR_LIMIT = 3000
text_splitter = RecursiveCharacterTextSplitter(chunk_size=2500, chunk_overlap=300, length_function=len)


def chunk_documents(parent_documents: List[Document], original_file_name: str, user_id: str, session_id: str) -> List[Document]:
    final_chunks = []

    for doc in parent_documents:
        if len(doc.page_content) <= SAFE_PAGE_CHAR_LIMIT:
            final_chunks.append(doc)
            continue

        if "### Extracted Document Tables:" in doc.page_content:
            narrative, table_block = doc.page_content.split("### Extracted Document Tables:", 1)
            table_block = "### Extracted Document Tables:" + table_block
        else:
            narrative, table_block = doc.page_content, ""

        sub_docs = text_splitter.split_documents([Document(page_content=narrative, metadata=doc.metadata)])
        for sub in sub_docs:
            if table_block:
                sub.page_content += "\n\n" + table_block
            final_chunks.append(sub)

    os.makedirs("./debug_logs", exist_ok=True)
    debug_output_path = f"./debug_logs/audit_{user_id}_{session_id}.txt"

    with open(debug_output_path, "a", encoding="utf-8") as txt_file:
        txt_file.write(f"=== CHUNK AUDIT LOG: {original_file_name} | {len(final_chunks)} SEGMENTS ===\n\n")
        for idx, chunk in enumerate(final_chunks, start=1):
            txt_file.write(f"--- CHUNK {idx} | Source: {chunk.metadata['source']} | Page: {chunk.metadata['page']} ---\n")
            txt_file.write(chunk.page_content)
            txt_file.write("\n\n" + "=" * 50 + "\n\n")

    return final_chunks
