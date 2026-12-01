"""File-handling helpers: safe saving and text extraction from PDF/DOCX/images."""
import logging
import re
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def classify_file_type(filename: str) -> str:
    """Map a filename extension to one of the FileType categories (pdf/image/docx/text)."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return "image"
    if ext == ".docx":
        return "docx"
    return "text"


def validate_and_save_upload(file: UploadFile) -> tuple[str, int]:
    """Validate an uploaded file against configured limits and persist it.

    Returns (saved_path, size_bytes). Raises 4xx HTTP errors on violations.
    """
    settings = get_settings()
    ext = Path(file.filename or "").suffix.lower()
    allowed = [e.lower() for e in settings.ALLOWED_FILE_EXTENSIONS]
    if ext not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type '{ext}' not allowed. Allowed: {', '.join(allowed)}",
        )

    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    storage = Path(settings.STORAGE_DIR)
    storage.mkdir(parents=True, exist_ok=True)
    # Randomize name to prevent path traversal / collisions / XSS via filename.
    safe_name = f"{uuid.uuid4().hex}{ext}"
    dest = storage / safe_name

    size = 0
    with open(dest, "wb") as out:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"File exceeds maximum size of {settings.MAX_FILE_SIZE_MB} MB",
                )
            out.write(chunk)
    return str(dest), size


def extract_text_from_pdf(path: str) -> str:
    """Best-effort PDF text extraction using pypdf when available."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as exc:  # pragma: no cover - depends on optional lib
        logger.warning("PDF extraction unavailable/failed: %s", exc)
        return ""


def extract_text_from_docx(path: str) -> str:
    """Best-effort DOCX extraction using python-docx when available."""
    try:
        import docx  # type: ignore

        document = docx.Document(path)
        return "\n".join(p.text for p in document.paragraphs)
    except Exception as exc:  # pragma: no cover
        logger.warning("DOCX extraction unavailable/failed: %s", exc)
        return ""


def extract_text_from_file(path: str, file_type: str) -> str:
    """Dispatch text extraction by file category; images fall back to OCR if present."""
    if file_type == "pdf":
        return extract_text_from_pdf(path)
    if file_type == "docx":
        return extract_text_from_docx(path)
    if file_type == "text":
        try:
            return Path(path).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""
    if file_type == "image":
        try:  # Optional OCR – gracefully degrade when not installed.
            from PIL import Image  # type: ignore
            import pytesseract  # type: ignore

            return pytesseract.image_to_string(Image.open(path))
        except Exception as exc:  # pragma: no cover
            logger.info("Image OCR unavailable: %s", exc)
            return ""
    return ""


def count_words(text: str) -> int:
    """Count whitespace-separated words (works for Arabic and English)."""
    return len(re.findall(r"\S+", text))
