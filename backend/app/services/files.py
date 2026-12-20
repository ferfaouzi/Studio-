"""Upload validation and text extraction for chat attachments.

The type is decided from the file's own bytes (magic numbers), never from the client's
Content-Type or extension. There is no malware scanner in this deployment, so files are
stored with scan_status="not_scanned" and are never executed.
"""

import base64
import io
import logging
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.ai_gateway.types import DocumentPart, ImagePart, Part
from app.core.config import get_settings
from app.execution.workspace import read_blob
from app.models import File

log = logging.getLogger(__name__)

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
PDF = "application/pdf"
TEXT_TYPES = {"text/plain", "text/markdown", "text/csv", "application/json"}
_TEXT_EXT = {".md": "text/markdown", ".csv": "text/csv", ".json": "application/json"}


class UploadRejected(ValueError):
    pass


@dataclass(frozen=True)
class Sniffed:
    mime: str
    kind: str  # image | pdf | text


def sniff(name: str, data: bytes) -> Sniffed:
    if not data:
        raise UploadRejected("empty file")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return Sniffed("image/png", "image")
    if data.startswith(b"\xff\xd8\xff"):
        return Sniffed("image/jpeg", "image")
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return Sniffed("image/gif", "image")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return Sniffed("image/webp", "image")
    if data.startswith(b"%PDF-"):
        return Sniffed(PDF, "pdf")
    if b"\x00" not in data[:8192]:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
            return Sniffed(_TEXT_EXT.get(ext, "text/plain"), "text")
    raise UploadRejected("unsupported file type (images, PDF and UTF-8 text are accepted)")


def check_pdf(data: bytes) -> int:
    """Open the PDF to reject corrupted or encrypted files at upload time. Returns pages."""
    try:
        r = PdfReader(io.BytesIO(data))
        if r.is_encrypted:
            raise UploadRejected("encrypted PDF")
        return len(r.pages)
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise UploadRejected("corrupted PDF") from exc


def pdf_text(data: bytes, limit: int) -> str:
    out: list[str] = []
    size = 0
    for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
        try:
            t = page.extract_text() or ""
        except Exception:  # one bad page must not lose the rest
            log.warning("pdf page %d could not be read", i)
            t = ""
        out.append(f"--- page {i} ---\n{t}")
        size += len(t)
        if size > limit:
            out.append("[... text truncated ...]")
            break
    return "\n".join(out)[:limit]


def to_parts(files: list[File]) -> tuple[tuple[Part, ...], str]:
    """Turn stored attachments into model input: binary parts plus inline text."""
    limit = get_settings().max_extracted_chars
    parts: list[Part] = []
    inline: list[str] = []
    for f in files:
        data = read_blob(f)
        name = f.path.rsplit("/", 1)[-1]
        if f.mime_type in IMAGE_TYPES:
            parts.append(ImagePart(f.mime_type, base64.b64encode(data).decode()))
        elif f.mime_type == PDF:
            parts.append(
                DocumentPart(PDF, base64.b64encode(data).decode(), name, pdf_text(data, limit))
            )
        else:
            text = data.decode("utf-8", errors="replace")[:limit]
            inline.append(f'<file name="{name}">\n{text}\n</file>')
    return tuple(parts), "\n\n".join(inline)


def estimate_tokens(text: str, parts: tuple[Part, ...] = ()) -> int:
    """Rough budget estimate (about 4 characters per token; fixed cost per image/page)."""
    n = len(text) // 4 + 4
    for p in parts:
        n += 1600 if isinstance(p, ImagePart) else len(p.text) // 4 + 1000
    return n
