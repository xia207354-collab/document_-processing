import io
import zipfile
from pathlib import Path
from urllib.parse import quote_from_bytes
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from ...schema import BatchParseResponse, MarkdownParseResponse, MineruUrlParseRequest, ParseError, ParseMeta
from ...services.document_to_markdown_service import (
    DocumentParseError,
    DocumentToMarkdownService,
)
from ...services.media_to_markdown_service import (
    MediaParseError,
    MediaToMarkdownService,
)
from ...services.media.file_type_detector import detect_url_type_and_hash
from ...services.request_log_store import (
    append_manual_log,
    bind_request_logs,
    get_request_logs,
    unbind_request_logs,
)
from ...services.user_parse_service import UserParseError, UserParseService


router = APIRouter()
service = DocumentToMarkdownService()
media_service = MediaToMarkdownService()
user_service = UserParseService(document_service=service, media_service=media_service)


def _managed_roots() -> tuple[Path, ...]:
    return (
        service.data_root.resolve(),
        user_service.cache_root.resolve(),
    )


def _ensure_path_in_managed_roots(path: Path, *, detail: str) -> None:
    for root in _managed_roots():
        try:
            path.relative_to(root)
            return
        except ValueError:
            continue
    raise HTTPException(status_code=400, detail=detail)


def _pick_markdown_file(directory: Path) -> Path | None:
    markdown_files = sorted(path for path in directory.glob("*.md") if path.is_file())
    if not markdown_files:
        return None
    hashed_candidates = [path for path in markdown_files if "_" in path.stem]
    return hashed_candidates[0] if hashed_candidates else markdown_files[0]


def _resolve_legacy_markdown_path(markdown_path: str) -> Path | None:
    requested = Path(markdown_path).expanduser()
    resolved = requested.resolve()
    if resolved.is_file():
        return resolved

    parent = resolved.parent
    if parent.is_dir():
        candidate = _pick_markdown_file(parent)
        if candidate is not None:
            return candidate.resolve()

    cache_root = user_service.cache_root.resolve()
    try:
        relative_parent = parent.relative_to(cache_root)
    except ValueError:
        return None

    if len(relative_parent.parts) != 1:
        return None

    legacy_hash = relative_parent.parts[0]
    for candidate_dir in sorted(cache_root.glob(f"*_{legacy_hash}")):
        if not candidate_dir.is_dir():
            continue
        candidate = _pick_markdown_file(candidate_dir)
        if candidate is not None:
            return candidate.resolve()

    return None


def _build_download_headers(download_name: str) -> dict[str, str]:
    ascii_name = download_name.encode("ascii", "ignore").decode("ascii").strip()
    if not ascii_name:
        ascii_name = "result.zip"
    elif not ascii_name.lower().endswith(".zip"):
        ascii_name = f"{ascii_name}.zip"

    encoded_name = quote_from_bytes(download_name.encode("utf-8"))
    return {
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{encoded_name}"
        ),
    }


def _normalize_whisper_language(language: str | None) -> str | None:
    if language is None:
        return None

    normalized = language.strip().lower()
    if normalized in {"", "string", "auto", "null", "none"}:
        return None

    aliases = {
        "ch": "zh",
        "zh-cn": "zh",
        "zh_cn": "zh",
        "cn": "zh",
        "eng": "en",
    }
    return aliases.get(normalized, normalized)


def _resolve_download_root(markdown_path: str) -> tuple[Path, Path]:
    md_path = _resolve_legacy_markdown_path(markdown_path)

    if md_path is None or not md_path.is_file():
        raise HTTPException(status_code=404, detail="Markdown file not found.")

    _ensure_path_in_managed_roots(md_path, detail="Invalid markdown path.")

    return md_path, md_path.parent


def _resolve_managed_file(file_path: str) -> Path:
    resolved = Path(file_path).expanduser().resolve()

    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="Requested file not found.")

    _ensure_path_in_managed_roots(resolved, detail="Invalid file path.")

    return resolved


def _resolve_asset_from_markdown(markdown_path: str, asset_path: str) -> Path:
    _, markdown_root = _resolve_download_root(markdown_path)
    candidate = (markdown_root / asset_path).resolve()

    _ensure_path_in_managed_roots(candidate, detail="Invalid asset path.")

    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Requested asset not found.")

    return candidate


def _download_remote_preview_asset(url: str) -> tuple[bytes, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid remote asset URL.")

    base_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    }
    header_candidates = [
        {**base_headers, "Referer": f"{parsed.scheme}://{parsed.netloc}/"},
        dict(base_headers),
    ]
    if parsed.netloc.endswith("csdnimg.cn"):
        header_candidates.append({**base_headers, "Referer": "https://blog.csdn.net/"})
        header_candidates.append({**base_headers, "Referer": "https://www.csdn.net/"})

    session = requests.Session()
    session.trust_env = False

    try:
        last_exc: Exception | None = None
        for headers in header_candidates:
            try:
                response = session.get(url, headers=headers, timeout=(20, 60))
                response.raise_for_status()
                return response.content, response.headers.get("Content-Type", "application/octet-stream")
            except requests.exceptions.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 403:
                    last_exc = exc
                    continue
                raise HTTPException(status_code=502, detail=f"Failed to fetch remote asset: {exc}") from exc
            except requests.exceptions.SSLError:
                try:
                    response = session.get(url, headers=headers, timeout=(20, 60), verify=False)
                    response.raise_for_status()
                    return response.content, response.headers.get("Content-Type", "application/octet-stream")
                except requests.exceptions.HTTPError as exc:
                    if exc.response is not None and exc.response.status_code == 403:
                        last_exc = exc
                        continue
                    raise HTTPException(status_code=502, detail=f"Failed to fetch remote asset: {exc}") from exc
                except requests.RequestException as exc:
                    last_exc = exc
                    continue
            except requests.RequestException as exc:
                last_exc = exc
                continue

        raise HTTPException(status_code=502, detail=f"Failed to fetch remote asset: {last_exc}")
    finally:
        session.close()


def _resolve_url_parse_options(
    *,
    url: str,
    requested_model_version: str,
    requested_is_ocr: bool,
) -> tuple[str, bool]:
    detection = detect_url_type_and_hash(url)

    if detection.detected_type == "html":
        return "MinerU-HTML", False
    if detection.detected_type == "pdf":
        return "vlm", False
    if detection.detected_type in {"word", "ppt"}:
        return "pipeline", False
    if detection.detected_type == "image":
        return "pipeline", True

    return requested_model_version, requested_is_ocr


@router.post("/parse/url", response_model=MarkdownParseResponse)
def parse_url(
    request: MineruUrlParseRequest,
    x_request_id: str | None = Header(default=None),
) -> MarkdownParseResponse | JSONResponse:
    token = bind_request_logs(x_request_id)
    append_manual_log(x_request_id, f"收到 URL 解析请求: {request.url}")
    try:
        model_version, is_ocr = _resolve_url_parse_options(
            url=str(request.url),
            requested_model_version=request.model_version,
            requested_is_ocr=request.is_ocr,
        )
        append_manual_log(
            x_request_id,
            f"URL 自动识别完成: model_version={model_version} is_ocr={is_ocr}",
        )
        return service.parse_url(
            url=str(request.url),
            model_version=model_version,
            language=request.language,
            enable_table=request.enable_table,
            enable_formula=request.enable_formula,
            is_ocr=is_ocr,
            page_ranges=request.page_ranges,
            no_cache=request.no_cache,
            cache_tolerance=request.cache_tolerance,
            enhance_images=request.enhance_images,
            enhance_tables=request.enhance_tables,
            enhance_code=request.enhance_code,
        )
    except DocumentParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    finally:
        unbind_request_logs(token)


@router.post("/parse/file", response_model=MarkdownParseResponse)
async def parse_file(
    file: UploadFile = File(..., description="要解析的本地文件。"),
    mineru_model_version: str = Form(
        "vlm",
        alias="model_version",
        description="MinerU 模型版本。普通文档推荐使用 vlm。",
    ),
    language: str = Form(
        "ch",
        description="文档主要语言。中文用 ch，英文用 en。",
    ),
    enable_table: bool = Form(True, description="是否启用表格识别。"),
    enable_formula: bool = Form(True, description="是否启用公式识别。"),
    is_ocr: bool = Form(
        False,
        description="是否启用 OCR。扫描件或图片型 PDF 建议开启。",
    ),
    page_ranges: str | None = Form(
        None,
        description='按页范围解析，例如 "1-3" 或 "2,4-6"；不传时默认解析全部页。',
    ),
    enhance_images: bool = Form(
        True,
        description="是否在 Markdown 生成后执行图片增强。",
    ),
    enhance_tables: bool = Form(
        True,
        description="是否在 Markdown 生成后执行表格增强。",
    ),
    enhance_code: bool = Form(
        True,
        description="是否在 Markdown 生成后执行代码增强。",
    ),
    x_request_id: str | None = Header(default=None),
) -> MarkdownParseResponse | JSONResponse:
    token = bind_request_logs(x_request_id)
    append_manual_log(x_request_id, f"收到文件解析请求: {file.filename}")
    try:
        return user_service.parse_file(
            uploaded_file=file,
            model_version=mineru_model_version,
            language=language,
            enable_table=enable_table,
            enable_formula=enable_formula,
            is_ocr=is_ocr,
            page_ranges=page_ranges,
            enhance_images=enhance_images,
            enhance_tables=enhance_tables,
            enhance_code=enhance_code,
        )
    except UserParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    except DocumentParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    except MediaParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    finally:
        unbind_request_logs(token)
        await file.close()


@router.post("/parse/files", response_model=BatchParseResponse)
async def parse_files(
    files: list[UploadFile] = File(..., description="要批量解析的本地文件列表。"),
    mineru_model_version: str = Form(
        "vlm",
        alias="model_version",
        description="MinerU 模型版本。普通文档推荐使用 vlm。",
    ),
    language: str = Form(
        "ch",
        description="文档主要语言。中文用 ch，英文用 en。",
    ),
    enable_table: bool = Form(True, description="是否启用表格识别。"),
    enable_formula: bool = Form(True, description="是否启用公式识别。"),
    is_ocr: bool = Form(
        False,
        description="是否启用 OCR。扫描件或图片型 PDF 建议开启。",
    ),
    enhance_images: bool = Form(
        True,
        description="是否在 Markdown 生成后执行图片增强。",
    ),
    enhance_tables: bool = Form(
        True,
        description="是否在 Markdown 生成后执行表格增强。",
    ),
    enhance_code: bool = Form(
        True,
        description="是否在 Markdown 生成后执行代码增强。",
    ),
    x_request_id: str | None = Header(default=None),
) -> BatchParseResponse | JSONResponse:
    token = bind_request_logs(x_request_id)
    append_manual_log(x_request_id, f"收到批量文件解析请求: {len(files)} 个文件")

    results: list[MarkdownParseResponse] = []
    errors: list[ParseError] = []
    completed = 0
    failed = 0

    try:
        for idx, file in enumerate(files):
            append_manual_log(x_request_id, f"处理文件 {idx + 1}/{len(files)}: {file.filename}")
            try:
                result = user_service.parse_file(
                    uploaded_file=file,
                    model_version=mineru_model_version,
                    language=language,
                    enable_table=enable_table,
                    enable_formula=enable_formula,
                    is_ocr=is_ocr,
                    page_ranges=None,
                    enhance_images=enhance_images,
                    enhance_tables=enhance_tables,
                    enhance_code=enhance_code,
                )
                results.append(result)
                if result.success:
                    completed += 1
                else:
                    failed += 1
                    if result.error:
                        errors.append(result.error)
            except UserParseError as exc:
                failed += 1
                error = exc.to_response()
                errors.append(ParseError(code=error.code, message=error.message))
                results.append(
                    MarkdownParseResponse(
                        success=False,
                        meta=ParseMeta(
                            source_type="file",
                            source_name=file.filename or "unknown",
                            model_version=mineru_model_version,
                            language=language,
                            enable_table=enable_table,
                            enable_formula=enable_formula,
                            is_ocr=is_ocr,
                        ),
                        error=ParseError(code=exc.code, message=exc.message),
                    )
                )
            except DocumentParseError as exc:
                failed += 1
                error = exc.to_response()
                errors.append(ParseError(code=error.code, message=error.message))
            except MediaParseError as exc:
                failed += 1
                error = exc.to_response()
                errors.append(ParseError(code=error.code, message=error.message))
            finally:
                await file.close()

        return BatchParseResponse(
            success=failed == 0,
            total=len(files),
            completed=completed,
            failed=failed,
            results=results,
            errors=errors if errors else None,
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": str(exc)}},
        )
    finally:
        unbind_request_logs(token)


@router.get("/logs/{request_id}")
def get_logs(request_id: str, after: int = 0) -> dict[str, object]:
    return get_request_logs(request_id, after)


@router.get("/download")
def download_result_bundle(
    markdown_path: str = Query(..., description="Absolute path to the generated Markdown file."),
) -> StreamingResponse:
    md_path, bundle_root = _resolve_download_root(markdown_path)
    archive_name = f"{md_path.stem}.zip"
    buffer = io.BytesIO()
    images_dir = bundle_root / "images"

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(md_path, arcname=md_path.name)
        if images_dir.is_dir():
            for path in images_dir.rglob("*"):
                if path.is_file():
                    archive.write(path, arcname=path.relative_to(bundle_root))
        else:
            for path in bundle_root.rglob("*"):
                if path == md_path:
                    continue
                if path.is_file() and "images" in path.parts:
                    archive.write(path, arcname=path.relative_to(bundle_root))

    buffer.seek(0)
    headers = _build_download_headers(archive_name)
    return StreamingResponse(buffer, media_type="application/zip", headers=headers)


@router.get("/preview/file")
def preview_result_file(
    path: str = Query(..., description="Absolute path to a generated result file."),
) -> FileResponse:
    file_path = _resolve_managed_file(path)
    return FileResponse(file_path)


@router.get("/preview/asset")
def preview_result_asset(
    markdown_path: str = Query(..., description="Absolute path to the generated Markdown file."),
    asset_path: str = Query(..., description="Relative asset path referenced by the Markdown file."),
) -> FileResponse:
    asset_file = _resolve_asset_from_markdown(markdown_path, asset_path)
    return FileResponse(asset_file)


@router.get("/preview/remote-asset")
def preview_remote_asset(
    url: str = Query(..., description="Remote asset URL referenced by the Markdown file."),
) -> Response:
    content, content_type = _download_remote_preview_asset(url)
    return Response(content=content, media_type=content_type)


@router.post("/parse/audio", response_model=MarkdownParseResponse)
async def parse_audio(
    file: UploadFile = File(..., description="Audio file to transcribe into Markdown."),
    whisper_model_version: str = Form(
        "tiny",
        alias="model_version",
        description="Whisper model name or local model directory.",
    ),
    device: str = Form("cpu", description="Inference device such as cpu or cuda."),
    compute_type: str = Form(
        "int8",
        description="Inference precision such as int8 or float16.",
    ),
    language: str | None = Form(
        None,
        description="Optional language code such as zh or en.",
    ),
    beam_size: int = Form(5, description="Beam size used during decoding."),
) -> MarkdownParseResponse | JSONResponse:
    try:
        normalized_language = _normalize_whisper_language(language)
        return media_service.parse_audio(
            uploaded_file=file,
            model_version=whisper_model_version,
            device=device,
            compute_type=compute_type,
            language=normalized_language,
            beam_size=beam_size,
        )
    except MediaParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    finally:
        await file.close()


@router.post("/parse/video", response_model=MarkdownParseResponse)
async def parse_video(
    file: UploadFile = File(..., description="Video file to transcribe into Markdown."),
    whisper_model_version: str = Form(
        "faster-whisper-tiny",
        alias="model_version",
        description="Whisper model name or local model directory.",
    ),
    device: str = Form("cpu", description="Inference device such as cpu or cuda."),
    compute_type: str = Form(
        "int8",
        description="Inference precision such as int8 or float16.",
    ),
    language: str | None = Form(
        None,
        description="Optional language code such as zh or en.",
    ),
    beam_size: int = Form(5, description="Beam size used during decoding."),
    keep_audio: bool = Form(
        False,
        description="Keep the temporary extracted audio file for debugging.",
    ),
) -> MarkdownParseResponse | JSONResponse:
    try:
        normalized_language = _normalize_whisper_language(language)
        return media_service.parse_video(
            uploaded_file=file,
            model_version=whisper_model_version,
            device=device,
            compute_type=compute_type,
            language=normalized_language,
            beam_size=beam_size,
            keep_audio=keep_audio,
        )
    except MediaParseError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_response().model_dump(),
        )
    finally:
        await file.close()
