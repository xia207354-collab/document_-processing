from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import UploadFile

from ..schema.mineru_models import MarkdownParseResponse, ParseError, ParseMeta
from .document_to_markdown_service import DocumentToMarkdownService
from .media.file_type_detector import (
    FileDetectionResult,
    detect_pdf_requires_ocr,
    detect_upload_file_type_and_hash,
    detect_url_type_and_hash,
)
from .media_to_markdown_service import MediaToMarkdownService
from .spreadsheet_to_markdown_service import SpreadsheetParseError, SpreadsheetToMarkdownService
from .storage_naming import build_hashed_base_name, build_hashed_markdown_file_name

class UserParseError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        source_type: str,
        source_name: str,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.source_type = source_type
        self.source_name = source_name

    def to_response(self) -> MarkdownParseResponse:
        return MarkdownParseResponse(
            success=False,
            task_id=None,
            batch_id=None,
            markdown=None,
            meta=ParseMeta(
                source_type=self.source_type,
                source_name=self.source_name,
                model_version="",
                mineru_state="failed",
                output_path=None,
                trace_id=None,
                warnings=[],
            ),
            error=ParseError(code=self.code, message=self.message),
        )


class UserParseService:
    def __init__(
        self,
        *,
        document_service: DocumentToMarkdownService | None = None,
        media_service: MediaToMarkdownService | None = None,
        spreadsheet_service: SpreadsheetToMarkdownService | None = None,
    ) -> None:
        self.document_service = document_service or DocumentToMarkdownService()
        self.media_service = media_service or MediaToMarkdownService()
        self.spreadsheet_service = spreadsheet_service or SpreadsheetToMarkdownService()
        root_dir = Path(__file__).resolve().parent.parent
        self.data_root = root_dir / "data"
        self.cache_root = root_dir / "cache"
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.cache_root.mkdir(parents=True, exist_ok=True)

    def parse(
        self,
        *,
        uploaded_file: UploadFile | None = None,
        url: str | None = None,
        file_options: dict[str, object] | None = None,
    ) -> MarkdownParseResponse:
        self._validate_input(uploaded_file=uploaded_file, url=url)

        if url is not None:
            detection = detect_url_type_and_hash(url)
            cached = self._load_cached_response(
                cache_hash=detection.hash,
                source_name=detection.source_name,
            )
            if cached is not None:
                return cached
            response = self._dispatch_url(url=url, detection=detection)
        else:
            assert uploaded_file is not None
            detection = detect_upload_file_type_and_hash(uploaded_file)
            parse_signature = self._build_file_parse_signature(
                detection=detection,
                uploaded_file=uploaded_file,
                file_options=file_options,
            )
            cached = self._load_cached_response(
                cache_hash=detection.hash,
                source_name=detection.source_name,
                expected_signature=parse_signature,
            )
            if cached is not None:
                return cached
            response = self._dispatch_file(
                uploaded_file=uploaded_file,
                detection=detection,
                file_options=file_options,
            )

        if response.success:
            self._store_cache(
                cache_hash=detection.hash,
                response=response,
                detection=detection,
                parse_signature=parse_signature if url is None else None,
            )
        return response

    def parse_url(self, *, url: str) -> MarkdownParseResponse:
        return self.parse(url=url)

    def parse_file(
        self,
        *,
        uploaded_file: UploadFile,
        model_version: str | None = None,
        language: str = "ch",
        enable_table: bool = True,
        enable_formula: bool = True,
        is_ocr: bool | None = None,
        page_ranges: str | None = None,
        enhance_images: bool = True,
        enhance_tables: bool = True,
        enhance_code: bool = True,
    ) -> MarkdownParseResponse:
        return self.parse(
            uploaded_file=uploaded_file,
            file_options={
                "model_version": model_version,
                "language": language,
                "enable_table": enable_table,
                "enable_formula": enable_formula,
                "is_ocr": is_ocr,
                "page_ranges": page_ranges,
                "enhance_images": enhance_images,
                "enhance_tables": enhance_tables,
                "enhance_code": enhance_code,
            },
        )

    @staticmethod
    def _validate_input(*, uploaded_file: UploadFile | None, url: str | None) -> None:
        if uploaded_file is None and not url:
            raise UserParseError(
                status_code=400,
                code="INPUT_REQUIRED",
                message="Provide either a file or a URL.",
                source_type="file",
                source_name="unknown",
            )
        if uploaded_file is not None and url:
            raise UserParseError(
                status_code=400,
                code="INPUT_CONFLICT",
                message="Provide either a file or a URL, not both.",
                source_type="file",
                source_name=Path(uploaded_file.filename or "uploaded_file").name,
            )

    def _dispatch_url(
        self,
        *,
        url: str,
        detection: FileDetectionResult,
    ) -> MarkdownParseResponse:
        if not detection.is_supported:
            raise UserParseError(
                status_code=400,
                code="UNSUPPORTED_URL_TYPE",
                message=f"Unsupported URL type: {detection.detected_type}",
                source_type="url",
                source_name=detection.source_name,
            )

        if detection.detected_type == "html":
            return self.document_service.parse_url(
                url=url,
                model_version="MinerU-HTML",
                language="ch",
                enable_table=True,
                enable_formula=True,
                is_ocr=False,
                page_ranges=None,
                no_cache=False,
                cache_tolerance=900,
                enhance_images=True,
                enhance_tables=True,
                enhance_code=True,
            )

        if detection.detected_type == "pdf":
            return self.document_service.parse_url(
                url=url,
                model_version="vlm",
                language="ch",
                enable_table=True,
                enable_formula=True,
                is_ocr=False,
                page_ranges=None,
                no_cache=False,
                cache_tolerance=900,
                enhance_images=True,
                enhance_tables=True,
                enhance_code=True,
            )

        if detection.detected_type in {"word", "ppt"}:
            return self.document_service.parse_url(
                url=url,
                model_version="pipeline",
                language="ch",
                enable_table=True,
                enable_formula=True,
                is_ocr=False,
                page_ranges=None,
                no_cache=False,
                cache_tolerance=900,
                enhance_images=True,
                enhance_tables=True,
                enhance_code=True,
            )

        if detection.detected_type == "excel":
            raise UserParseError(
                status_code=400,
                code="UNSUPPORTED_URL_TYPE",
                message="Excel URL parsing is not supported yet. Please upload the spreadsheet file directly.",
                source_type="url",
                source_name=detection.source_name,
            )

        if detection.detected_type == "image":
            return self.document_service.parse_url(
                url=url,
                model_version="pipeline",
                language="ch",
                enable_table=True,
                enable_formula=True,
                is_ocr=True,
                page_ranges=None,
                no_cache=False,
                cache_tolerance=900,
                enhance_images=True,
                enhance_tables=True,
                enhance_code=True,
            )

        raise UserParseError(
            status_code=400,
            code="UNSUPPORTED_URL_TYPE",
            message=f"Unsupported URL type: {detection.detected_type}",
            source_type="url",
            source_name=detection.source_name,
        )

    def _dispatch_file(
        self,
        *,
        uploaded_file: UploadFile,
        detection: FileDetectionResult,
        file_options: dict[str, object] | None = None,
    ) -> MarkdownParseResponse:
        if not detection.is_supported:
            raise UserParseError(
                status_code=400,
                code="UNSUPPORTED_FILE_TYPE",
                message=f"Unsupported file type: {detection.detected_type}",
                source_type="file",
                source_name=detection.source_name,
            )

        options = self._resolve_file_options(
            detection=detection,
            uploaded_file=uploaded_file,
            file_options=file_options,
        )

        if detection.detected_type == "pdf":
            return self.document_service.parse_file(
                uploaded_file=uploaded_file,
                content_hash=detection.hash,
                model_version=str(options["model_version"]),
                language=str(options["language"]),
                enable_table=bool(options["enable_table"]),
                enable_formula=bool(options["enable_formula"]),
                is_ocr=bool(options["is_ocr"]),
                page_ranges=options["page_ranges"],
                enhance_images=bool(options["enhance_images"]),
                enhance_tables=bool(options["enhance_tables"]),
                enhance_code=bool(options["enhance_code"]),
            )

        if detection.detected_type in {"word", "ppt"}:
            return self.document_service.parse_file(
                uploaded_file=uploaded_file,
                content_hash=detection.hash,
                model_version=str(options["model_version"]),
                language=str(options["language"]),
                enable_table=bool(options["enable_table"]),
                enable_formula=bool(options["enable_formula"]),
                is_ocr=bool(options["is_ocr"]),
                page_ranges=options["page_ranges"],
                enhance_images=bool(options["enhance_images"]),
                enhance_tables=bool(options["enhance_tables"]),
                enhance_code=bool(options["enhance_code"]),
            )

        if detection.detected_type == "excel":
            try:
                return self.spreadsheet_service.parse_file(
                    uploaded_file=uploaded_file,
                    content_hash=detection.hash,
                )
            except SpreadsheetParseError as exc:
                raise UserParseError(
                    status_code=exc.status_code,
                    code=exc.code,
                    message=exc.message,
                    source_type="file",
                    source_name=detection.source_name,
                ) from exc

        if detection.detected_type == "image":
            return self.document_service.parse_file(
                uploaded_file=uploaded_file,
                content_hash=detection.hash,
                model_version=str(options["model_version"]),
                language=str(options["language"]),
                enable_table=bool(options["enable_table"]),
                enable_formula=bool(options["enable_formula"]),
                is_ocr=bool(options["is_ocr"]),
                page_ranges=options["page_ranges"],
                enhance_images=bool(options["enhance_images"]),
                enhance_tables=bool(options["enhance_tables"]),
                enhance_code=bool(options["enhance_code"]),
            )

        if detection.detected_type == "audio":
            return self.media_service.parse_audio(
                uploaded_file=uploaded_file,
                model_version="tiny",
                language=None,
            )

        if detection.detected_type == "video":
            return self.media_service.parse_video(
                uploaded_file=uploaded_file,
                model_version="faster-whisper-tiny",
                language=None,
            )

        if detection.detected_type == "text":
            return self._parse_text_file(
                uploaded_file=uploaded_file,
                detection=detection,
                options=options,
            )

        raise UserParseError(
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
            message=f"Unsupported file type: {detection.detected_type}",
            source_type="file",
            source_name=detection.source_name,
        )

    def _load_cached_response(
        self,
        *,
        cache_hash: str,
        source_name: str,
        expected_signature: dict[str, object] | None = None,
    ) -> MarkdownParseResponse | None:
        cache_dir = self._resolve_cache_dir_for_load(
            cache_hash=cache_hash,
            source_name=source_name,
        )
        meta_path = cache_dir / "meta.json"
        if not meta_path.exists():
            return None
        meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
        if expected_signature is not None and meta_payload.get("parse_signature") != expected_signature:
            return None

        markdown_file_name = meta_payload.get("markdown_file_name") or build_hashed_markdown_file_name(
            source_name,
            cache_hash,
        )
        markdown_path = cache_dir / markdown_file_name
        if not markdown_path.exists():
            return None

        markdown = markdown_path.read_text(encoding="utf-8")
        task_id = str(uuid.uuid4())
        cached_output_path = str(markdown_path)

        return MarkdownParseResponse(
            success=True,
            task_id=task_id,
            batch_id=None,
            markdown=markdown,
            meta=ParseMeta(
                source_type=meta_payload["source_type"],
                source_name=source_name,
                model_version=meta_payload["model_version"],
                mineru_state="done",
                output_path=cached_output_path,
                trace_id=None,
                warnings=[
                    "served from cache",
                    f"cache path: {cache_dir}",
                ],
            ),
        )

    def _store_cache(
        self,
        *,
        cache_hash: str,
        response: MarkdownParseResponse,
        detection: FileDetectionResult,
        parse_signature: dict[str, object] | None = None,
    ) -> None:
        if response.markdown is None or response.meta.output_path is None:
            return

        cache_dir = self._build_cache_dir(
            cache_hash=cache_hash,
            source_name=detection.source_name,
        )
        source_bundle_dir = Path(response.meta.output_path).expanduser().resolve().parent
        if not source_bundle_dir.exists():
            return

        if cache_dir.exists():
            shutil.rmtree(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        for item in source_bundle_dir.iterdir():
            destination = cache_dir / item.name
            if item.is_dir():
                shutil.copytree(item, destination)
            else:
                shutil.copy2(item, destination)

        markdown_file_name = Path(response.meta.output_path).name
        (cache_dir / "meta.json").write_text(
            json.dumps(
                {
                    "hash": cache_hash,
                    "source_type": response.meta.source_type,
                    "source_name": detection.source_name,
                    "detected_type": detection.detected_type,
                    "model_version": response.meta.model_version,
                    "markdown_file_name": markdown_file_name,
                    "parse_signature": parse_signature,
                    "is_ocr": bool(
                        detection.detected_type == "image"
                        or (
                            detection.detected_type == "pdf"
                            and response.meta.model_version == "vlm"
                        )
                    ),
                    "cached": False,
                },
                ensure_ascii=False,
                indent=2,
                ),
            encoding="utf-8",
        )

    def _resolve_file_options(
        self,
        *,
        detection: FileDetectionResult,
        uploaded_file: UploadFile | None,
        file_options: dict[str, object] | None,
    ) -> dict[str, object]:
        options = dict(file_options or {})
        if detection.detected_type == "pdf":
            default_model_version = "vlm"
        elif detection.detected_type == "excel":
            default_model_version = SpreadsheetToMarkdownService.MODEL_VERSION
        else:
            default_model_version = "pipeline"
        default_is_ocr = (
            detect_pdf_requires_ocr(uploaded_file)
            if detection.detected_type == "pdf" and uploaded_file is not None
            else detection.detected_type == "image"
        )
        normalized_page_ranges = options.get("page_ranges")
        if isinstance(normalized_page_ranges, str):
            normalized_page_ranges = normalized_page_ranges.strip() or None

        return {
            "model_version": options.get("model_version") or default_model_version,
            "language": options.get("language") or "ch",
            "enable_table": bool(options.get("enable_table", True)),
            "enable_formula": bool(options.get("enable_formula", True)),
            "is_ocr": default_is_ocr if options.get("is_ocr") is None else bool(options["is_ocr"]),
            "page_ranges": normalized_page_ranges,
            "enhance_images": bool(options.get("enhance_images", True)),
            "enhance_tables": bool(options.get("enhance_tables", True)),
            "enhance_code": bool(options.get("enhance_code", True)),
        }

    def _build_file_parse_signature(
        self,
        *,
        detection: FileDetectionResult,
        uploaded_file: UploadFile | None,
        file_options: dict[str, object] | None,
    ) -> dict[str, object]:
        if detection.detected_type == "excel":
            return {
                "detected_type": detection.detected_type,
                "model_version": SpreadsheetToMarkdownService.MODEL_VERSION,
            }

        resolved = self._resolve_file_options(
            detection=detection,
            uploaded_file=uploaded_file,
            file_options=file_options,
        )
        return {
            "detected_type": detection.detected_type,
            "model_version": resolved["model_version"],
            "language": resolved["language"],
            "enable_table": resolved["enable_table"],
            "enable_formula": resolved["enable_formula"],
            "is_ocr": resolved["is_ocr"],
            "page_ranges": resolved["page_ranges"],
            "enhance_images": resolved["enhance_images"],
            "enhance_tables": resolved["enhance_tables"],
            "enhance_code": resolved["enhance_code"],
        }

    def _build_cache_dir(self, *, cache_hash: str, source_name: str) -> Path:
        return self.cache_root / build_hashed_base_name(source_name, cache_hash)

    def _resolve_cache_dir_for_load(self, *, cache_hash: str, source_name: str) -> Path:
        preferred = self._build_cache_dir(cache_hash=cache_hash, source_name=source_name)
        if preferred.exists():
            return preferred

        for candidate in self.cache_root.glob(f"*_{cache_hash}"):
            if not candidate.is_dir():
                continue
            shutil.copytree(candidate, preferred)
            return preferred

        return preferred

    def _parse_text_file(
        self,
        *,
        uploaded_file: UploadFile,
        detection: FileDetectionResult,
        options: dict[str, object],
    ) -> MarkdownParseResponse:
        import io as io_module

        content_bytes = uploaded_file.file.read()
        try:
            content = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            try:
                content = content_bytes.decode("gbk")
            except UnicodeDecodeError:
                content = content_bytes.decode("latin1")

        source_name = detection.source_name
        cache_dir = self._build_cache_dir(
            cache_hash=detection.hash,
            source_name=source_name,
        )
        cache_dir.mkdir(parents=True, exist_ok=True)

        markdown_content = f"# {source_name}\n\n{content}"
        md_file_path = cache_dir / "full.md"
        md_file_path.write_text(markdown_content, encoding="utf-8")

        meta = ParseMeta(
            source_type="file",
            source_name=source_name,
            model_version=str(options.get("model_version", "text")),
            mineru_state="done",  # 添加这一行
            language=str(options.get("language", "ch")),
            enable_table=bool(options.get("enable_table", True)),
            enable_formula=bool(options.get("enable_formula", True)),
            is_ocr=bool(options.get("is_ocr", False)),
            output_path=str(md_file_path),  # 建议也添加 output_path
            trace_id=None,  # 可选
            warnings=[],  # 可选
        )

        return MarkdownParseResponse(
            success=True,
            task_id=None,
            batch_id=None,
            markdown=markdown_content,
            meta=meta,
            error=None,
        )
