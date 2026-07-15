"""OCR fallback used by both the PDF parser (low-quality-text pages) and
the standalone image parser (png/jpg/tiff uploads)."""
import pytesseract
import fitz  # PyMuPDF
from PIL import Image


def ocr_pdf_page(file_path: str, page_num: int, zoom: float = 150 / 72) -> str:
    """Rasterizes one PDF page and OCRs it. page_num is 1-indexed."""
    with fitz.open(file_path) as fitz_doc:
        fitz_page = fitz_doc.load_page(page_num - 1)
        pix = fitz_page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        try:
            return pytesseract.image_to_string(img, config="--psm 6")
        finally:
            img.close()


def ocr_image_file(file_path: str) -> str:
    """OCRs a standalone image file (png/jpg/jpeg/tiff upload)."""
    img = Image.open(file_path)
    try:
        return pytesseract.image_to_string(img)
    finally:
        img.close()
