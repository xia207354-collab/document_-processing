from __future__ import annotations

import base64
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

import fitz
from fastapi import UploadFile


_IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".webp",
    ".tiff",
    ".tif",
    ".jp2",
}
_HTML_EXTENSIONS = {".html", ".htm"}
_TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}
_WORD_EXTENSIONS = {".doc", ".docx", ".dot", ".dotx", ".odt", ".rtf"}
_PPT_EXTENSIONS = {".ppt", ".pptx", ".pps", ".ppsx"}
_EXCEL_EXTENSIONS = {".xls", ".xlsx", ".xlsm", ".xlsb", ".csv", ".ods"}
_AUDIO_EXTENSIONS = {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a"}
_VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv"}


@dataclass(frozen=True)
class FileDetectionResult:
    source_kind: str
    detected_type: str
    hash: str
    source_name: str
    suffix: str
    is_supported: bool

    def to_dict(self) -> dict[str, str | bool]:
        return asdict(self)


def _hash_bytes(payload: bytes) -> str:
    digest = hashlib.sha256(payload).digest()
    return base64.b32encode(digest).decode("utf-8").rstrip("=")


def _normalize_suffix(source_name: str) -> str:
    path = source_name.split("?")[0].split("#")[0]
    path = unquote(path)
    return Path(path).suffix.lower()


def _detect_type_from_suffix(suffix: str, *, default_url_type: str = "html") -> str:
    if suffix == ".pdf":
        return "pdf"
    if suffix in _HTML_EXTENSIONS:
        return "html"
    if suffix in _TEXT_EXTENSIONS:
        return "text"
    if suffix in _WORD_EXTENSIONS:
        return "word"
    if suffix in _EXCEL_EXTENSIONS:
        return "excel"
    if suffix in _PPT_EXTENSIONS:
        return "ppt"
    if suffix in _IMAGE_EXTENSIONS:
        return "image"
    if suffix in _AUDIO_EXTENSIONS:
        return "audio"
    if suffix in _VIDEO_EXTENSIONS:
        return "video"
    if suffix == "":
        return default_url_type
    return "unknown"


def _is_supported_type(detected_type: str) -> bool:
    return detected_type in {"html", "pdf", "word", "excel", "ppt", "image", "audio", "video", "text"}


def detect_url_type_and_hash(url: str) -> FileDetectionResult:
    normalized = (url or "").strip()
    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("The provided value is not a valid http/https URL.")

    suffix = _normalize_suffix(parsed.path or "")
    detected_type = _detect_type_from_suffix(suffix, default_url_type="html")
    source_name = Path(parsed.path).name or parsed.netloc
    return FileDetectionResult(
        source_kind="url",
        detected_type=detected_type,
        hash=_hash_bytes(normalized.encode("utf-8")),
        source_name=source_name,
        suffix=suffix,
        is_supported=_is_supported_type(detected_type),
    )


def detect_upload_file_type_and_hash(uploaded_file: UploadFile) -> FileDetectionResult:
    source_name = Path(uploaded_file.filename or "uploaded_file").name
    suffix = _normalize_suffix(source_name)
    payload = _read_upload_bytes(uploaded_file)
    detected_type = _detect_type_from_upload_bytes(suffix, payload)
    return FileDetectionResult(
        source_kind="file",
        detected_type=detected_type,
        hash=_hash_bytes(payload),
        source_name=source_name,
        suffix=suffix,
        is_supported=_is_supported_type(detected_type),
    )


def detect_pdf_requires_ocr(uploaded_file: UploadFile) -> bool:
    payload = _read_upload_bytes(uploaded_file)
    if not payload.startswith(b"%PDF"):
        return False

    try:
        document = fitz.open(stream=payload, filetype="pdf")
    except Exception:
        return False

    try:
        sample_pages = min(2, document.page_count)
        extracted_chars = 0
        for page_index in range(sample_pages):
            extracted_chars += len(document.load_page(page_index).get_text().strip())
        return extracted_chars < 20
    finally:
        document.close()


def _detect_type_from_upload_bytes(suffix: str, payload: bytes) -> str:
    if payload.startswith(b"%PDF"):
        return "pdf"
    if payload.startswith(b"\xFF\xD8\xFF"):
        return "image"
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if payload.startswith((b"GIF87a", b"GIF89a")):
        return "image"
    if payload.startswith(b"RIFF") and payload[8:12] == b"WEBP":
        return "image"
    return _detect_type_from_suffix(suffix, default_url_type="unknown")


def _read_upload_bytes(uploaded_file: UploadFile) -> bytes:
    uploaded_file.file.seek(0)
    payload = uploaded_file.file.read()
    uploaded_file.file.seek(0)
    return payload
