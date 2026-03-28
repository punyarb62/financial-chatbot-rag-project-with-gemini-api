"""EasyOCR service — local text extraction from slip images.

Runs locally, zero API cost. Extracts raw text which is then
passed to Gemini for structured parsing (text-only, no vision needed).
"""

import io
import logging

from PIL import Image
import easyocr

logger = logging.getLogger(__name__)

# Initialize once
_reader: easyocr.Reader | None = None

MAX_WIDTH = 800  # resize large images for faster OCR


def get_reader() -> easyocr.Reader:
    global _reader
    if _reader is None:
        logger.info("Initializing EasyOCR...")
        _reader = easyocr.Reader(["th", "en"], gpu=False)
        logger.info("EasyOCR ready")
    return _reader


def _resize_image(image_bytes: bytes) -> bytes:
    """Resize image to MAX_WIDTH if larger. Smaller image = much faster OCR."""
    img = Image.open(io.BytesIO(image_bytes))
    w, h = img.size
    if w > MAX_WIDTH:
        ratio = MAX_WIDTH / w
        new_size = (MAX_WIDTH, int(h * ratio))
        img = img.resize(new_size, Image.LANCZOS)
        logger.info(f"Resized {w}x{h} → {new_size[0]}x{new_size[1]}")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def extract_text(image_bytes: bytes) -> str:
    """Extract text from image bytes using EasyOCR.

    Resizes large images first for speed, then runs OCR.
    """
    image_bytes = _resize_image(image_bytes)
    reader = get_reader()
    results = reader.readtext(image_bytes, detail=0, paragraph=True)
    text = "\n".join(results)
    logger.info(f"OCR extracted: {text[:200]}")
    return text
