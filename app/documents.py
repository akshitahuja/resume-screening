from io import BytesIO
from pathlib import Path
import re
import pymupdf
from docx import Document


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    return name[:160] or "upload"


def extract_document_text(file_bytes: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        chunks = []
        with pymupdf.open(stream=file_bytes, filetype="pdf") as pdf:
            for index, page in enumerate(pdf, start=1):
                text = page.get_text("text").strip()
                if text:
                    chunks.append(f"[PAGE {index}]\n{text}")
        result = "\n\n".join(chunks)
    elif suffix == ".docx":
        doc = Document(BytesIO(file_bytes))
        chunks = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    chunks.append(" | ".join(cells))
        result = "\n".join(chunks)
    else:
        raise ValueError("Only PDF and DOCX files are supported. Please convert legacy .doc files to .docx.")
    if not result.strip():
        raise ValueError("No readable text was found. The file may be scanned; OCR is not included in this MVP.")
    return result
