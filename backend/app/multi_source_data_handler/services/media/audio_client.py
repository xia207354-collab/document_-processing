"""使用 faster-whisper 在本地执行语音转文字。

用法示例:
    python audio_client.py
    python audio_client.py audio.mp3 --model tiny

说明:
    - 默认读取同目录下的 audio.mp3。
    - 首次运行会自动下载模型权重。
    - 输出为纯文本。
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SSL_VERIFICATION", "1")
os.environ.setdefault("CURL_CA_BUNDLE", "")
os.environ.setdefault("REQUESTS_CA_BUNDLE", "")

import requests
import urllib3
from faster_whisper import WhisperModel
from opencc import OpenCC

try:
    from huggingface_hub import configure_http_backend
except ImportError:  # Older huggingface_hub versions do not expose this helper.
    configure_http_backend = None


DEFAULT_AUDIO_FILE = Path(__file__).with_name("audio.mp3")
DEFAULT_MODEL = "tiny"
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE_TYPE = "int8"
_SIMPLE_CHINESE_CONVERTER = OpenCC("t2s")

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def _configure_huggingface_http_backend() -> None:
    if configure_http_backend is None:
        return

    def backend_factory() -> requests.Session:
        session = requests.Session()
        session.verify = False
        return session

    configure_http_backend(backend_factory=backend_factory)


def transcribe_audio(
    audio_file: str,
    model_name: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
    compute_type: str = DEFAULT_COMPUTE_TYPE,
    language: str | None = None,
    beam_size: int = 5,
) -> str:
    """使用 faster-whisper 转写本地音频文件。"""
    file_path = Path(audio_file)
    if not file_path.exists():
        raise FileNotFoundError(f"文件不存在: {audio_file}")

    _configure_huggingface_http_backend()

    # 优先使用工作区内的本地模型目录（workspace/models/<model_name> 或 workspace/models/faster-whisper-tiny）
    workspace_models_dir = Path(__file__).parent / "models"
    local_model_path: Path | None = None
    candidate = workspace_models_dir / model_name
    if candidate.exists():
        local_model_path = candidate
    else:
        # 常见的本地模型目录名称（我们复制到 models/faster-whisper-tiny）
        fallback = workspace_models_dir / "faster-whisper-tiny"
        if fallback.exists():
            local_model_path = fallback

    if local_model_path is not None:
        model = WhisperModel(str(local_model_path), device=device, compute_type=compute_type)
    else:
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(file_path),
        language=language,
        beam_size=beam_size,
    )

    texts = []
    for segment in segments_iter:
        segment_text = segment.text.strip()
        texts.append(segment_text)

    return _SIMPLE_CHINESE_CONVERTER.convert("".join(texts).strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="使用 faster-whisper 本地转写音频")
    parser.add_argument(
        "audio_file",
        nargs="?",
        default=str(DEFAULT_AUDIO_FILE),
        help="音频文件路径，默认使用同目录下的 audio.mp3",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="模型名，默认 tiny")
    parser.add_argument("--device", default=DEFAULT_DEVICE, help="运行设备，默认 cpu")
    parser.add_argument(
        "--compute-type",
        default=DEFAULT_COMPUTE_TYPE,
        help="推理精度，默认 int8；也可用 float16、int8_float16 等",
    )
    parser.add_argument("--language", default=None, help="音频语言，例如 zh、en；不填则自动检测")
    parser.add_argument("--beam-size", type=int, default=5, help="解码 beam size，默认 5")
    args = parser.parse_args()

    reply = transcribe_audio(
        args.audio_file,
        model_name=args.model,
        device=args.device,
        compute_type=args.compute_type,
        language=args.language,
        beam_size=args.beam_size,
    )
    print(reply)


if __name__ == "__main__":
    main()
