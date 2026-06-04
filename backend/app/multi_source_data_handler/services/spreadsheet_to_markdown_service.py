from __future__ import annotations

import csv
import io
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from fastapi import UploadFile

from ..schema.mineru_models import MarkdownParseResponse, ParseError, ParseMeta
from .storage_naming import build_hashed_base_name, build_hashed_markdown_file_name


@dataclass
class SpreadsheetParseContext:
    source_name: str
    model_version: str
    content_hash: str | None = None
    output_path: str | None = None
    task_id: str | None = None
    warnings: list[str] = field(default_factory=list)


class SpreadsheetParseError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        context: SpreadsheetParseContext,
        process_state: str = "failed",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context
        self.process_state = process_state

    def to_response(self) -> MarkdownParseResponse:
        return MarkdownParseResponse(
            success=False,
            task_id=self.context.task_id,
            batch_id=None,
            markdown=None,
            meta=ParseMeta(
                source_type="file",
                source_name=self.context.source_name,
                model_version=self.context.model_version,
                mineru_state=self.process_state,
                output_path=self.context.output_path,
                trace_id=None,
                warnings=self.context.warnings,
            ),
            error=ParseError(code=self.code, message=self.message),
        )


class SpreadsheetToMarkdownService:
    SUPPORTED_EXTENSIONS = {".csv", ".xls", ".xlsx", ".xlsm"}
    MODEL_VERSION = "local-excel"

    def __init__(self) -> None:
        self.data_root = Path(__file__).resolve().parent.parent / "data"
        self.data_root.mkdir(parents=True, exist_ok=True)

    def parse_file(
        self,
        *,
        uploaded_file: UploadFile,
        content_hash: str | None = None,
    ) -> MarkdownParseResponse:
        source_name = Path(uploaded_file.filename or "uploaded_spreadsheet").name
        context = SpreadsheetParseContext(
            source_name=source_name,
            model_version=self.MODEL_VERSION,
            content_hash=content_hash,
            task_id=str(uuid.uuid4()),
        )
        self._validate_file_name(context)

        try:
            markdown = self._build_markdown(uploaded_file=uploaded_file, context=context)
            output_dir = self._prepare_output_dir(context)
            markdown_path = output_dir / build_hashed_markdown_file_name(
                context.source_name,
                context.content_hash or output_dir.name,
            )
            markdown_path.write_text(markdown, encoding="utf-8")
            context.output_path = str(markdown_path)

            return MarkdownParseResponse(
                success=True,
                task_id=context.task_id,
                batch_id=None,
                markdown=markdown,
                meta=ParseMeta(
                    source_type="file",
                    source_name=context.source_name,
                    model_version=context.model_version,
                    mineru_state="done",
                    output_path=context.output_path,
                    trace_id=None,
                    warnings=context.warnings,
                ),
            )
        except SpreadsheetParseError:
            raise
        except Exception as exc:
            raise SpreadsheetParseError(
                status_code=500,
                code="SPREADSHEET_PARSE_FAILED",
                message=str(exc),
                context=context,
            ) from exc

    def _build_markdown(
        self,
        *,
        uploaded_file: UploadFile,
        context: SpreadsheetParseContext,
    ) -> str:
        suffix = Path(context.source_name).suffix.lower()
        payload = self._read_upload_bytes(uploaded_file)

        if suffix == ".csv":
            frames = {"Sheet1": self._read_csv(payload)}
        else:
            frames = self._read_excel(payload, suffix=suffix, context=context)

        title = Path(context.source_name).stem or "spreadsheet"
        sections = [f"# {title}"]
        for sheet_name, frame in frames.items():
            sections.append(f"\n## {sheet_name}\n")
            sections.append(self._frame_to_markdown(frame))

        return "\n".join(sections).strip() + "\n"

    def _read_excel(
        self,
        payload: bytes,
        *,
        suffix: str,
        context: SpreadsheetParseContext,
    ) -> dict[str, pd.DataFrame]:
        engine = None
        if suffix == ".xls":
            engine = "xlrd"

        try:
            return pd.read_excel(
                io.BytesIO(payload),
                sheet_name=None,
                dtype=object,
                engine=engine,
            )
        except ImportError as exc:
            raise SpreadsheetParseError(
                status_code=500,
                code="SPREADSHEET_ENGINE_MISSING",
                message=f"Missing spreadsheet parser dependency: {exc}",
                context=context,
            ) from exc
        except ValueError as exc:
            raise SpreadsheetParseError(
                status_code=400,
                code="UNSUPPORTED_SPREADSHEET_TYPE",
                message=str(exc),
                context=context,
                process_state="invalid",
            ) from exc

    def _read_csv(self, payload: bytes) -> pd.DataFrame:
        last_error: Exception | None = None
        for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                text = payload.decode(encoding)
                dialect = csv.Sniffer().sniff(text[:2048]) if text.strip() else csv.excel
                return pd.read_csv(io.StringIO(text), dtype=object, sep=dialect.delimiter)
            except Exception as exc:
                last_error = exc
                continue

        if last_error is not None:
            raise last_error
        return pd.DataFrame()

    @staticmethod
    def _frame_to_markdown(frame: pd.DataFrame) -> str:
        normalized = frame.copy()
        normalized = normalized.astype(object)
        normalized = normalized.where(pd.notna(normalized), "")
        normalized.columns = [
            str(column).strip() if str(column).strip() else f"Column {index + 1}"
            for index, column in enumerate(normalized.columns)
        ]
        if normalized.empty and len(normalized.columns) == 0:
            return "_Empty sheet_"

        headers = [SpreadsheetToMarkdownService._stringify_cell(value) for value in normalized.columns]
        if not headers:
            return "_Empty sheet_"

        header_line = f"| {' | '.join(headers)} |"
        separator_line = f"| {' | '.join('---' for _ in headers)} |"

        rows: list[str] = []
        for row in normalized.itertuples(index=False, name=None):
            cells = [SpreadsheetToMarkdownService._stringify_cell(value) for value in row]
            rows.append(f"| {' | '.join(cells)} |")

        if not rows:
            rows.append(f"| {' | '.join('' for _ in headers)} |")

        return "\n".join([header_line, separator_line, *rows])

    @staticmethod
    def _stringify_cell(value: object) -> str:
        text = str(value).replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\n", "<br>")
        text = text.replace("|", "\\|")
        return text

    def _prepare_output_dir(self, context: SpreadsheetParseContext) -> Path:
        dir_name = (
            build_hashed_base_name(context.source_name, context.content_hash)
            if context.content_hash
            else str(context.task_id or uuid.uuid4())
        )
        output_dir = self.data_root / dir_name
        if output_dir.exists():
            for child in output_dir.iterdir():
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        else:
            output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _validate_file_name(self, context: SpreadsheetParseContext) -> None:
        suffix = Path(context.source_name).suffix.lower()
        if suffix not in self.SUPPORTED_EXTENSIONS:
            raise SpreadsheetParseError(
                status_code=400,
                code="UNSUPPORTED_SPREADSHEET_TYPE",
                message=(
                    "Unsupported spreadsheet type. Allowed types: "
                    + ", ".join(sorted(self.SUPPORTED_EXTENSIONS))
                ),
                context=context,
                process_state="invalid",
            )

    @staticmethod
    def _read_upload_bytes(uploaded_file: UploadFile) -> bytes:
        uploaded_file.file.seek(0)
        payload = uploaded_file.file.read()
        uploaded_file.file.seek(0)
        return payload
