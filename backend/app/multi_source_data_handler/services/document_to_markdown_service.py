from __future__ import annotations

import io
import logging
import shutil
import time
import zipfile
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from urllib.parse import urlparse

from fastapi import UploadFile

from .mineru_client import MineruApiError, MineruClient
from .storage_naming import build_hashed_base_name, build_hashed_markdown_file_name
from ..schema.mineru_models import MarkdownParseResponse, ParseError, ParseMeta


logger = logging.getLogger(__name__)


@dataclass
class ParseContext:
    source_type: str
    source_name: str
    model_version: str
    content_hash: str | None = None
    output_path: str | None = None
    task_id: str | None = None
    batch_id: str | None = None
    trace_id: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class MarkdownEnhanceOptions:
    enhance_images: bool = True
    enhance_tables: bool = True
    enhance_code: bool = True


class DocumentParseError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        context: ParseContext,
        mineru_state: str = "failed",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context
        self.mineru_state = mineru_state

    def to_response(self) -> MarkdownParseResponse:
        return MarkdownParseResponse(
            success=False,
            task_id=self.context.task_id,
            batch_id=self.context.batch_id,
            markdown=None,
            meta=ParseMeta(
                source_type=self.context.source_type,
                source_name=self.context.source_name,
                model_version=self.context.model_version,
                mineru_state=self.mineru_state,
                output_path=self.context.output_path,
                trace_id=self.context.trace_id,
                warnings=self.context.warnings,
            ),
            error=ParseError(code=self.code, message=self.message),
        )


class DocumentToMarkdownService:
    ALLOWED_FILE_EXTENSIONS = {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".jp2",
        ".webp",
        ".gif",
        ".bmp",
        ".doc",
        ".docx",
        ".ppt",
        ".pptx",
        ".html",
        ".htm",
    }
    ALLOWED_MODEL_VERSIONS = {"pipeline", "vlm", "MinerU-HTML", "ocr"}

    def __init__(
        self,
        client: MineruClient | None = None,
        *,
        poll_interval: int = 3,
        poll_timeout: int = 300,
    ) -> None:
        self.client = client or MineruClient()
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.data_root = Path(__file__).resolve().parent.parent / "data"
        self.data_root.mkdir(parents=True, exist_ok=True)
        self._image_enhancer = None
        self._table_enhancer = None
        self._code_enhancer = None

    def parse_url(
        self,
        *,
        url: str,
       model_version: str = None,
        language: str = "ch",
        enable_table: bool = True,
        enable_formula: bool = True,
        is_ocr: bool = False,
        page_ranges: str | None = None,
        no_cache: bool = False,
        cache_tolerance: int = 900,
        enhance_images: bool = True,
        enhance_tables: bool = True,
        enhance_code: bool = True,
    ) -> MarkdownParseResponse:
        # 如果没有指定模型，根据 URL 自动选择
        if model_version is None:
            if url.lower().endswith(('.html', '.htm')):
                model_version = "ocr"  # HTML 文件使用 OCR 模型
                logger.info("检测到 HTML 文件，自动切换模型: %s", model_version)
            else:
                model_version = "vlm"  # PDF/图片使用 vlm 模型
        
        context = ParseContext(
            source_type="url",
            source_name=self._infer_source_name_from_url(url),
            model_version=model_version,
        )
        logger.info("开始解析远程文档: source=%s model=%s", url, model_version)
        self._validate_model_version(context)

        payload = {
            "url": url,
            "model_version": model_version,
            "language": language,
            "enable_table": enable_table,
            "enable_formula": enable_formula,
            "is_ocr": is_ocr,
            "no_cache": no_cache,
            "cache_tolerance": cache_tolerance,
        }
        if page_ranges:
            payload["page_ranges"] = page_ranges

        try:
            submit_result = self.client.submit_url_task(payload)
            context.task_id = submit_result["data"]["task_id"]
            context.trace_id = submit_result.get("trace_id")
            output_dir = self._prepare_output_dir(context)
            logger.info("创建输出目录: output_dir=%s", output_dir)
            logger.info(
                "MinerU URL 任务提交成功: task_id=%s trace_id=%s",
                context.task_id,
                context.trace_id,
            )
            task_result = self._poll_single_until_done(context)
            markdown = self._extract_result_archive(
                zip_url=task_result["data"]["full_zip_url"],
                output_dir=output_dir,
                context=context,
            )
            markdown = self._apply_markdown_enhancements(
                context=context,
                markdown=markdown,
                options=MarkdownEnhanceOptions(
                    enhance_images=enhance_images,
                    enhance_tables=enhance_tables,
                    enhance_code=enhance_code,
                ),
            )
            logger.info("远程文档解析完成: output=%s", context.output_path)
            return self._build_success_response(context, markdown, task_result["data"]["state"])
        except MineruApiError as exc:
            raise self._wrap_api_error(exc, context) from exc

    def parse_file(
        self,
        *,
        uploaded_file: UploadFile,
        content_hash: str | None = None,
        model_version: str = "vlm",
        language: str = "ch",
        enable_table: bool = True,
        enable_formula: bool = True,
        is_ocr: bool = False,
        page_ranges: str | None = None,
        enhance_images: bool = True,
        enhance_tables: bool = True,
        enhance_code: bool = True,
    ) -> MarkdownParseResponse:
        source_name = Path(uploaded_file.filename or "uploaded_file").name
        context = ParseContext(
            source_type="file",
            source_name=source_name,
            model_version=model_version,
            content_hash=content_hash,
        )
        logger.info("开始解析本地文件: source=%s model=%s", source_name, model_version)
        self._validate_model_version(context)
        self._validate_file_name(context)

        try:
            payload = {
                "model_version": model_version,
                "language": language,
                "enable_table": enable_table,
                "enable_formula": enable_formula,
                "files": [
                    {
                        "name": source_name,
                        "is_ocr": is_ocr,
                    }
                ],
            }
            if page_ranges:
                payload["files"][0]["page_ranges"] = page_ranges

            submit_result = self.client.create_file_upload_batch(payload)
            context.batch_id = submit_result["data"]["batch_id"]
            context.trace_id = submit_result.get("trace_id")
            upload_url = submit_result["data"]["file_urls"][0]
            output_dir = self._prepare_output_dir(context)
            logger.info("创建输出目录: output_dir=%s", output_dir)
            logger.info(
                "MinerU 文件任务提交成功: batch_id=%s trace_id=%s",
                context.batch_id,
                context.trace_id,
            )

            file_size = self._get_upload_file_size(uploaded_file)
            uploaded_file.file.seek(0)
            self.client.upload_file_stream(
                upload_url,
                uploaded_file.file,
                file_name=source_name,
                file_size=file_size,
            )

            batch_result = self._poll_batch_until_done(context)
            markdown = self._extract_result_archive(
                zip_url=batch_result["full_zip_url"],
                output_dir=output_dir,
                context=context,
            )
            markdown = self._apply_markdown_enhancements(
                context=context,
                markdown=markdown,
                options=MarkdownEnhanceOptions(
                    enhance_images=enhance_images,
                    enhance_tables=enhance_tables,
                    enhance_code=enhance_code,
                ),
            )
            logger.info("本地文件解析完成: output=%s", context.output_path)
            return self._build_success_response(context, markdown, batch_result["state"])
        except MineruApiError as exc:
            raise self._wrap_api_error(exc, context) from exc

    def _poll_single_until_done(self, context: ParseContext) -> dict:
        deadline = time.monotonic() + self.poll_timeout
        start_time = time.monotonic()
        last_state = None

        while time.monotonic() < deadline:
            result = self.client.get_task_result(context.task_id or "")
            context.trace_id = result.get("trace_id") or context.trace_id
            state = result["data"].get("state", "unknown")
            elapsed = int(time.monotonic() - start_time)

            if state != last_state:
                logger.info(
                    "URL 任务状态更新: task_id=%s state=%s elapsed=%ss",
                    context.task_id,
                    state,
                    elapsed,
                )
                last_state = state

            if state == "done":
                return result
            if state == "failed":
                raise DocumentParseError(
                    status_code=422,
                    code="MINERU_FAILED",
                    message=result["data"].get("err_msg") or "MinerU failed to parse the URL resource.",
                    context=context,
                    mineru_state=state,
                )
            time.sleep(self.poll_interval)

        raise DocumentParseError(
            status_code=504,
            code="MINERU_TIMEOUT",
            message="Timed out while waiting for MinerU to finish parsing the URL resource.",
            context=context,
            mineru_state="timeout",
        )

    def _poll_batch_until_done(self, context: ParseContext) -> dict:
        deadline = time.monotonic() + self.poll_timeout
        start_time = time.monotonic()
        last_state = None

        while time.monotonic() < deadline:
            result = self.client.get_batch_result(context.batch_id or "")
            context.trace_id = result.get("trace_id") or context.trace_id
            extract_results = result["data"].get("extract_result", [])
            file_result = self._match_batch_file_result(extract_results, context.source_name)
            state = file_result.get("state", "unknown")
            elapsed = int(time.monotonic() - start_time)

            if state != last_state:
                logger.info(
                    "文件任务状态更新: batch_id=%s file=%s state=%s elapsed=%ss",
                    context.batch_id,
                    context.source_name,
                    state,
                    elapsed,
                )
                progress = file_result.get("extract_progress", {})
                if progress:
                    logger.info(
                        "文件任务进度: extracted_pages=%s total_pages=%s",
                        progress.get("extracted_pages"),
                        progress.get("total_pages"),
                    )
                last_state = state

            if state == "done":
                return file_result
            if state == "failed":
                raise DocumentParseError(
                    status_code=422,
                    code="MINERU_FAILED",
                    message=file_result.get("err_msg") or "MinerU failed to parse the uploaded file.",
                    context=context,
                    mineru_state=state,
                )
            time.sleep(self.poll_interval)

        raise DocumentParseError(
            status_code=504,
            code="MINERU_TIMEOUT",
            message="Timed out while waiting for MinerU to finish parsing the uploaded file.",
            context=context,
            mineru_state="timeout",
        )

    def _match_batch_file_result(self, extract_results: list[dict], source_name: str) -> dict:
        if not extract_results:
            return {}

        normalized_source = source_name.lower()
        for item in extract_results:
            if item.get("file_name", "").lower() == normalized_source:
                return item
        return extract_results[0]

    def _extract_result_archive(
        self,
        *,
        zip_url: str,
        output_dir: Path,
        context: ParseContext,
    ) -> str:
        zip_bytes = self.client.download_file_bytes(zip_url)
        logger.info("开始解压 MinerU 结果到输出目录: output_dir=%s", output_dir)

        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zip_file:
                zip_file.extractall(output_dir)
        except zipfile.BadZipFile as exc:
            raise DocumentParseError(
                status_code=500,
                code="ZIP_INVALID",
                message="MinerU returned an invalid ZIP archive.",
                context=context,
            ) from exc

        markdown_files = list(output_dir.rglob("full.md"))
        if not markdown_files:
            raise DocumentParseError(
                status_code=500,
                code="MARKDOWN_NOT_FOUND",
                message="The MinerU result archive does not contain full.md.",
                context=context,
            )

        markdown_path = self._finalize_markdown_path(
            context=context,
            markdown_path=markdown_files[0],
        )
        context.output_path = str(markdown_path)
        logger.info("提取 Markdown 成功: file=%s", markdown_path)
        return markdown_path.read_text(encoding="utf-8")

    def _build_success_response(
        self,
        context: ParseContext,
        markdown: str,
        mineru_state: str,
    ) -> MarkdownParseResponse:
        return MarkdownParseResponse(
            success=True,
            task_id=context.task_id,
            batch_id=context.batch_id,
            markdown=markdown,
            meta=ParseMeta(
                source_type=context.source_type,
                source_name=context.source_name,
                model_version=context.model_version,
                mineru_state=mineru_state,
                output_path=context.output_path,
                trace_id=context.trace_id,
                warnings=context.warnings,
            ),
        )

    def _apply_markdown_enhancements(
        self,
        *,
        context: ParseContext,
        markdown: str,
        options: MarkdownEnhanceOptions,
    ) -> str:
        if not context.output_path:
            return markdown

        md_path = Path(context.output_path)
        selected_enhancers = self._get_selected_enhancers(options)
        if not selected_enhancers:
            return markdown

        for enhance_name, enhancer in selected_enhancers:
            try:
                enhancer.enhance_markdown(
                    md_path=str(md_path),
                    output_path=str(md_path),
                    in_place=True,
                    replace_existing=True,
                )
            except Exception as exc:
                logger.warning(
                    "Markdown enhancement failed: source=%s step=%s output=%s error=%s",
                    context.source_name,
                    enhance_name,
                    md_path,
                    exc,
                )
                context.warnings.append(f"{enhance_name} enhancement skipped: {exc}")

        return md_path.read_text(encoding="utf-8")

    def _get_selected_enhancers(
        self,
        options: MarkdownEnhanceOptions,
    ) -> list[tuple[str, object]]:
        enhancers: list[tuple[str, object]] = []
        if options.enhance_images:
            enhancers.append(("image", self._load_image_enhancer()))
        if options.enhance_tables:
            enhancers.append(("table", self._load_table_enhancer()))
        if options.enhance_code:
            enhancers.append(("code", self._load_code_enhancer()))
        return enhancers

    def _load_image_enhancer(self):
        if self._image_enhancer is None:
            service_cls = import_module(
                ".enhance.md_image_enhance_service",
                package=__package__,
            ).MarkdownImageEnhanceService
            self._image_enhancer = service_cls()
        return self._image_enhancer

    def _load_table_enhancer(self):
        if self._table_enhancer is None:
            service_cls = import_module(
                ".enhance.md_table_enhance_service",
                package=__package__,
            ).MarkdownTableEnhanceService
            self._table_enhancer = service_cls()
        return self._table_enhancer

    def _load_code_enhancer(self):
        if self._code_enhancer is None:
            service_cls = import_module(
                ".enhance.md_code_enhance_service",
                package=__package__,
            ).MarkdownCodeEnhanceService
            self._code_enhancer = service_cls()
        return self._code_enhancer

    def _wrap_api_error(self, exc: MineruApiError, context: ParseContext) -> DocumentParseError:
        context.trace_id = exc.trace_id or context.trace_id
        logger.error(
            "MinerU 调用失败: source=%s task_id=%s batch_id=%s trace_id=%s code=%s message=%s",
            context.source_name,
            context.task_id,
            context.batch_id,
            context.trace_id,
            exc.code,
            exc.message,
        )
        return DocumentParseError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            context=context,
        )

    def _infer_source_name_from_url(self, url: str) -> str:
        path = urlparse(url).path
        name = Path(path).name
        return name or "remote_resource"

    def _prepare_output_dir(self, context: ParseContext) -> Path:
        output_dir = self._build_output_dir(context)
        if context.source_type == "file" and context.content_hash and output_dir.exists():
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _build_output_dir(self, context: ParseContext) -> Path:
        if context.source_type == "file" and context.content_hash:
            return self.data_root / build_hashed_base_name(context.source_name, context.content_hash)

        task_dir_name = context.task_id or context.batch_id
        if not task_dir_name:
            raise DocumentParseError(
                status_code=500,
                code="TASK_ID_MISSING",
                message="Task identifier is missing and output directory cannot be created.",
                context=context,
            )
        return self.data_root / task_dir_name

    def _finalize_markdown_path(self, *, context: ParseContext, markdown_path: Path) -> Path:
        if context.source_type != "file" or not context.content_hash:
            return markdown_path

        target_path = markdown_path.with_name(
            build_hashed_markdown_file_name(context.source_name, context.content_hash)
        )
        if markdown_path.resolve() == target_path.resolve():
            return markdown_path

        if target_path.exists():
            target_path.unlink()
        markdown_path.replace(target_path)
        return target_path

    def _get_upload_file_size(self, uploaded_file: UploadFile) -> int | None:
        current_pos = uploaded_file.file.tell()
        uploaded_file.file.seek(0, 2)
        file_size = uploaded_file.file.tell()
        uploaded_file.file.seek(current_pos)
        return file_size

    def _validate_model_version(self, context: ParseContext) -> None:
        if context.model_version not in self.ALLOWED_MODEL_VERSIONS:
            raise DocumentParseError(
                status_code=400,
                code="INVALID_MODEL_VERSION",
                message=f"Unsupported model_version: {context.model_version}",
                context=context,
                mineru_state="invalid",
            )

    def _validate_file_name(self, context: ParseContext) -> None:
        suffix = Path(context.source_name).suffix.lower()
        if suffix not in self.ALLOWED_FILE_EXTENSIONS:
            raise DocumentParseError(
                status_code=400,
                code="UNSUPPORTED_FILE_TYPE",
                message=(
                    "Unsupported file type. Allowed types: "
                    + ", ".join(sorted(self.ALLOWED_FILE_EXTENSIONS))
                ),
                context=context,
                mineru_state="invalid",
            )
