import os
import concurrent.futures
from functools import partial
from typing import List, Optional

from langchain_core.documents import Document
from pypdf import PdfReader
import pdfplumber

from ocr.engine import ocr_pdf_page

# The Celery worker calls this service's /parse endpoint; the worker's own
# concurrency setting (concurrency=3 in docker-compose) determines how many
# files run at once, so each file's internal thread count stays capped to
# leave headroom. Override with an env var if you move this to a bigger
# machine.
DEFAULT_PARSER_WORKERS = max(2, min(3, (os.cpu_count() or 4) - 2))
PARSER_MAX_WORKERS = int(os.getenv("PARSER_MAX_WORKERS", DEFAULT_PARSER_WORKERS))


def _parse_page_worker(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str, page_num: int) -> Optional[Document]:
    try:
        tables = []
        raw_text = ""
        image_summary_context = ""
        used_fallback = False
        needs_forced_rotation = False
        has_images = False

        # --- STEP 1: pdfplumber pass — layout inspection + normal extraction ---
        with pdfplumber.open(file_path) as pdf:
            if page_num > len(pdf.pages):
                return None
            page = pdf.pages[page_num - 1]

            try:
                has_images = len(page.images) > 0 or len(page.rects) > 15
                if has_images:
                    image_summary_context = "\n[Visual Content Note: Page contains embedded visual layers.]"

                if page.width > page.height:
                    needs_forced_rotation = True
                else:
                    chars = page.chars
                    if chars and len(chars) > 100:
                        sampled_chars = chars[::20]
                        vertical_chars = sum(
                            1 for c in sampled_chars
                            if c.get("orientation") in ["up", "down"] or c.get("upright") == 0
                        )
                        if vertical_chars / len(sampled_chars) > 0.30:
                            needs_forced_rotation = True
            except Exception:
                needs_forced_rotation = False
                used_fallback = True

            # --- STEP 2: NATIVE ROTATION CHECK + CORRECTION VIA PYPDF ---
            pypdf_page = None
            native_rotation = 0
            try:
                local_reader = PdfReader(file_path)
                pypdf_page = local_reader.pages[page_num - 1]
                native_rotation = pypdf_page.get("/Rotate", 0)
            except Exception:
                print(f"   ⚠️ Page {page_num}: Could not fetch page rotation metadata.")

            if (native_rotation in [90, 270] or needs_forced_rotation) and pypdf_page is not None and not used_fallback:
                rotation_angle = (360 - native_rotation) if native_rotation in [90, 270] else 90
                print(f"   -> Page {page_num}: Adjusting layout by {rotation_angle}° to normalize horizontal reading axis...")
                try:
                    pypdf_page.rotate(rotation_angle)
                    raw_text = pypdf_page.extract_text() or ""
                    used_fallback = True
                except Exception as e:
                    print(f"   ⚠️ Rotation parsing stream bottleneck on Page {page_num}: {e}")

            # --- STEP 3: Normal extraction path if rotation wasn't needed ---
            if not used_fallback:
                try:
                    tables = page.extract_tables()
                    raw_text = page.extract_text() or ""
                except Exception:
                    print(f"   ⚠️ Layout stream bottleneck on Page {page_num}. Executing recovery...")
                    try:
                        if pypdf_page is not None:
                            raw_text = pypdf_page.extract_text() or ""
                            used_fallback = True
                    except Exception:
                        print(f"   ❌ Critical Error: Page {page_num} unreadable. Skipping.")
                        return None

            # --- STEP 4: last-resort recovery if fallback path produced nothing ---
            if used_fallback and not raw_text and pypdf_page is not None:
                try:
                    raw_text = pypdf_page.extract_text() or ""
                except Exception:
                    print(f"   ❌ Critical Recovery Error: Page {page_num} completely unparseable.")
                    return None

        # --- STEP 5: OCR fallback only when extracted text is genuinely poor/missing ---
        if len(raw_text.strip()) < 50:
            try:
                ocr_text = ocr_pdf_page(file_path, page_num)
                if len(ocr_text.strip()) > len(raw_text.strip()):
                    raw_text = ocr_text
                    image_summary_context += "\n[System Note: Text extracted via OCR.]"
            except Exception as e:
                print(f"OCR failed on page {page_num}: {e}")

        cleaned_lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        sanitized_text = "\n".join(cleaned_lines)

        table_markdown = ""
        if tables and not used_fallback:
            for table in tables:
                cleaned_table = [[str(cell) if cell is not None else "" for cell in row] for row in table]
                for row in cleaned_table:
                    if any(row):
                        table_markdown += "| " + " | ".join(row) + " |\n"
                table_markdown += "\n"

        combined_content = f"ATTENTION LLM: FILE: '{file_name}' | PAGE: {page_num} {image_summary_context}\n" + sanitized_text
        if table_markdown:
            combined_content += "\n\n### Extracted Document Tables:\n" + table_markdown
        elif used_fallback:
            combined_content += "\n\n[System Note: Text structurally layout-normalized and parsed via horizontal fallback stream.]"

        return Document(
            page_content=combined_content,
            metadata={
                "source": file_name,
                "page": page_num,
                "has_table": bool(table_markdown),
                "has_images": has_images,
                "was_rotated": used_fallback,
                "user_id": user_id,
                "session_id": session_id,
                "file_id": file_id,
            },
        )
    except Exception as e:
        print(f"Error processing page {page_num}: {e}")
        return None


def parse_pdf(file_path: str, file_name: str, user_id: str, session_id: str, file_id: str) -> List[Document]:
    try:
        reader = PdfReader(file_path)
        total_pages = len(reader.pages)
    except Exception as e:
        print(f"Failed to read PDF pages: {e}")
        return []

    if total_pages == 0:
        return []

    print(f"[Thread Parser] {total_pages} pages across up to {PARSER_MAX_WORKERS} thread workers...")

    if total_pages <= 2 or PARSER_MAX_WORKERS <= 1:
        results = [
            _parse_page_worker(file_path, file_name, user_id, session_id, file_id, p)
            for p in range(1, total_pages + 1)
        ]
        return [r for r in results if r is not None]

    worker_fn = partial(_parse_page_worker, file_path, file_name, user_id, session_id, file_id)
    page_numbers = list(range(1, total_pages + 1))
    parent_documents: List[Document] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=PARSER_MAX_WORKERS) as executor:
        for res in executor.map(worker_fn, page_numbers):
            if res is not None:
                parent_documents.append(res)

    return parent_documents
