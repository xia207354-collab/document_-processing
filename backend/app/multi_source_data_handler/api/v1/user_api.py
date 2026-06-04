from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import JSONResponse

from ...schema import MarkdownParseResponse
from ...services.document_to_markdown_service import DocumentParseError
from ...services.media_to_markdown_service import MediaParseError
from ...services.user_parse_service import UserParseError, UserParseService


router = APIRouter()
service = UserParseService()


@router.post("/parse/url", response_model=MarkdownParseResponse)
async def parse_url(
    url: str = Form(..., description="远程 URL。"),
) -> MarkdownParseResponse | JSONResponse:
    try:
        return service.parse_url(url=url)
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


@router.post("/parse/file", response_model=MarkdownParseResponse)
async def parse_file(
    file: UploadFile = File(..., description="上传文件。"),
) -> MarkdownParseResponse | JSONResponse:
    try:
        return service.parse_file(uploaded_file=file)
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
        await file.close()
