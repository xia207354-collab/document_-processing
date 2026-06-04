from __future__ import annotations

import importlib
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import UploadFile

from ..schema.mineru_models import MarkdownParseResponse, ParseError, ParseMeta


@dataclass
class MediaParseContext:
    source_type: str
    source_name: str
    model_version: str
    output_path: str | None = None
    task_id: str | None = None
    warnings: list[str] = field(default_factory=list)


class MediaParseError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        context: MediaParseContext,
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
                source_type=self.context.source_type,
                source_name=self.context.source_name,
                model_version=self.context.model_version,
                mineru_state=self.process_state,
                output_path=self.context.output_path,
                trace_id=None,
                warnings=self.context.warnings,
            ),
            error=ParseError(code=self.code, message=self.message),
        )


class MediaToMarkdownService:
    AUDIO_EXTENSIONS = {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}
    VIDEO_EXTENSIONS = {".avi", ".flv", ".mkv", ".mov", ".mp4", ".webm", ".wmv"}

    def __init__(self) -> None:
        self.data_root = Path(__file__).resolve().parent.parent / "data"
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.workspace_root = Path(__file__).resolve().parents[4]
        self.media_code_dir = self._locate_media_code_dir()
        self._ensure_media_code_on_path()
        self._audio_transcriber = None
        self._video_transcriber = None

    def parse_audio(
        self,
        *,
        uploaded_file: UploadFile,
        model_version: str = "tiny",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = None,
        beam_size: int = 5,
    ) -> MarkdownParseResponse:
        return self._parse_media(
            uploaded_file=uploaded_file,
            source_type="audio",
            model_version=model_version,
            device=device,
            compute_type=compute_type,
            language=language,
            beam_size=beam_size,
        )

    def parse_video(
        self,
        *,
        uploaded_file: UploadFile,
        model_version: str = "faster-whisper-tiny",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = None,
        beam_size: int = 5,
        keep_audio: bool = False,
    ) -> MarkdownParseResponse:
        return self._parse_media(
            uploaded_file=uploaded_file,
            source_type="video",
            model_version=model_version,
            device=device,
            compute_type=compute_type,
            language=language,
            beam_size=beam_size,
            keep_audio=keep_audio,
        )

    def _parse_media(
        self,
        *,
        uploaded_file: UploadFile,
        source_type: str,
        model_version: str,
        device: str,
        compute_type: str,
        language: str | None,
        beam_size: int,
        keep_audio: bool = False,
    ) -> MarkdownParseResponse:
        source_name = Path(uploaded_file.filename or f"uploaded_{source_type}").name
        context = MediaParseContext(
            source_type=source_type,
            source_name=source_name,
            model_version=model_version,
            task_id=str(uuid.uuid4()),
        )
        self._validate_file_name(context)

        output_dir = self.data_root / (context.task_id or str(uuid.uuid4()))
        output_dir.mkdir(parents=True, exist_ok=True)

        input_suffix = Path(source_name).suffix.lower()
        saved_input = output_dir / f"{output_dir.name}_origin{input_suffix}"
        self._save_upload(uploaded_file, saved_input)

        try:
            transcript = self._transcribe(
                source_path=saved_input,
                source_type=source_type,
                model_version=model_version,
                device=device,
                compute_type=compute_type,
                language=language,
                beam_size=beam_size,
                keep_audio=keep_audio,
            )
            markdown = self._build_markdown(
                source_name=source_name, transcript=transcript
            )
            markdown_path = output_dir / "full.md"
            markdown_path.write_text(markdown, encoding="utf-8")
            context.output_path = str(markdown_path)

            return MarkdownParseResponse(
                success=True,
                task_id=context.task_id,
                batch_id=None,
                markdown=markdown,
                meta=ParseMeta(
                    source_type=context.source_type,
                    source_name=context.source_name,
                    model_version=context.model_version,
                    mineru_state="done",
                    output_path=context.output_path,
                    trace_id=None,
                    warnings=context.warnings,
                ),
            )
        except MediaParseError:
            raise
        except Exception as exc:
            raise MediaParseError(
                status_code=500,
                code="MEDIA_TRANSCRIBE_FAILED",
                message=str(exc),
                context=context,
            ) from exc

    def _transcribe(
        self,
        *,
        source_path: Path,
        source_type: str,
        model_version: str,
        device: str,
        compute_type: str,
        language: str | None,
        beam_size: int,
        keep_audio: bool,
    ) -> str:
        if source_type == "audio":
            transcribe_audio = self._load_audio_transcriber()
            return transcribe_audio(
                str(source_path),
                model_name=model_version,
                device=device,
                compute_type=compute_type,
                language=language,
                beam_size=beam_size,
            )

        transcribe_video = self._load_video_transcriber()
        return transcribe_video(
            str(source_path),
            model=model_version,
            device=device,
            compute_type=compute_type,
            language=language,
            beam_size=beam_size,
            keep_audio=keep_audio,
        )

    def _load_audio_transcriber(self):
        if self._audio_transcriber is None:
            try:
                transcribe_audio = importlib.import_module("audio_client").transcribe_audio
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Failed to import audio transcriber from "
                    f"{self.media_code_dir / 'audio_client.py'}: missing dependency "
                    f"'{exc.name}'. Install required packages such as "
                    "'faster-whisper' and 'opencc-python-reimplemented'."
                ) from exc
            except ImportError as exc:
                raise RuntimeError(
                    "Failed to import audio transcriber from "
                    f"{self.media_code_dir / 'audio_client.py'}: {exc}"
                ) from exc
            self._audio_transcriber = transcribe_audio
        return self._audio_transcriber

    def _load_video_transcriber(self):
        if self._video_transcriber is None:
            try:
                transcribe_video = importlib.import_module("video_client").transcribe_video
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Failed to import video transcriber from "
                    f"{self.media_code_dir / 'video_client.py'}: missing dependency "
                    f"'{exc.name}'. Install required packages such as "
                    "'av', 'faster-whisper', and 'opencc-python-reimplemented'."
                ) from exc
            except ImportError as exc:
                raise RuntimeError(
                    "Failed to import video transcriber from "
                    f"{self.media_code_dir / 'video_client.py'}: {exc}"
                ) from exc
            self._video_transcriber = transcribe_video
        return self._video_transcriber

    def _ensure_media_code_on_path(self) -> None:
        media_code_path = str(self.media_code_dir)
        if media_code_path not in sys.path:
            sys.path.insert(0, media_code_path)

    def _locate_media_code_dir(self) -> Path:
        for candidate in self.workspace_root.iterdir():
            if candidate.is_dir() and self._is_media_code_dir(candidate):
                return candidate

        for candidate in self.workspace_root.rglob("*"):
            if candidate.is_dir() and self._is_media_code_dir(candidate):
                return candidate

        raise RuntimeError(
            "Could not locate the media code directory containing audio_client.py and video_client.py."
        )

    @staticmethod
    def _is_media_code_dir(path: Path) -> bool:
        return (path / "audio_client.py").is_file() and (
            path / "video_client.py"
        ).is_file()

    def _validate_file_name(self, context: MediaParseContext) -> None:
        suffix = Path(context.source_name).suffix.lower()
        if context.source_type == "audio" and suffix not in self.AUDIO_EXTENSIONS:
            raise MediaParseError(
                status_code=400,
                code="UNSUPPORTED_AUDIO_TYPE",
                message=(
                    "Unsupported audio type. Allowed types: "
                    + ", ".join(sorted(self.AUDIO_EXTENSIONS))
                ),
                context=context,
                process_state="invalid",
            )

        if context.source_type == "video" and suffix not in self.VIDEO_EXTENSIONS:
            raise MediaParseError(
                status_code=400,
                code="UNSUPPORTED_VIDEO_TYPE",
                message=(
                    "Unsupported video type. Allowed types: "
                    + ", ".join(sorted(self.VIDEO_EXTENSIONS))
                ),
                context=context,
                process_state="invalid",
            )

    @staticmethod
    def _save_upload(uploaded_file: UploadFile, destination: Path) -> None:
        uploaded_file.file.seek(0)
        with destination.open("wb") as target:
            shutil.copyfileobj(uploaded_file.file, target)

    @staticmethod
    def _build_markdown(*, source_name: str, transcript: str) -> str:
        cleaned = transcript.strip() or "(empty transcript)"
        title = Path(source_name).stem or "transcript"
        return f"# {title}\n\n{cleaned}\n"
