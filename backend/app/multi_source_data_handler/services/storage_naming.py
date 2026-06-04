from __future__ import annotations

import re
from pathlib import Path


_WINDOWS_RESERVED_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE = re.compile(r"\s+")


def build_hashed_base_name(
    source_name: str,
    content_hash: str,
    *,
    default_stem: str = "document",
    max_stem_length: int = 80,
) -> str:
    stem = Path(source_name or default_stem).stem or default_stem
    sanitized = _WINDOWS_RESERVED_CHARS.sub("_", stem).strip().rstrip(".")
    sanitized = _WHITESPACE.sub(" ", sanitized)
    if not sanitized:
        sanitized = default_stem
    if max_stem_length > 0:
        sanitized = sanitized[:max_stem_length].rstrip(" .") or default_stem
    return f"{sanitized}_{content_hash}"


def build_hashed_markdown_file_name(source_name: str, content_hash: str) -> str:
    return f"{build_hashed_base_name(source_name, content_hash)}.md"
