"""从视频中提取音频并调用 `audio_client.transcribe_audio` 生成文字。

用法示例:
    python video_client.py input.mp4
    python video_client.py input.mov --model faster-whisper-tiny

依赖:
    - 需要安装 PyAV，用于直接解码视频音轨。
"""

from __future__ import annotations

import argparse
import json
import tempfile
import wave
from pathlib import Path

import av
import numpy as np

from audio_client import transcribe_audio


DEFAULT_VIDEO_FILE = Path(__file__).with_name("video.mp4")


def extract_audio_from_video(video_path: Path, out_audio: Path) -> None:
    """使用 PyAV 从视频中解码音轨并写出单声道 16k WAV 音频。"""
    try:
        container = av.open(str(video_path))
    except av.AVError as exc:
        raise RuntimeError(f"打开视频失败: {exc}") from exc

    audio_stream = next((stream for stream in container.streams if stream.type == "audio"), None)
    if audio_stream is None:
        container.close()
        raise RuntimeError("视频中未找到音轨")

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    try:
        with wave.open(str(out_audio), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)

            for packet in container.demux(audio_stream):
                for frame in packet.decode():
                    for resampled_frame in resampler.resample(frame):
                        samples = resampled_frame.to_ndarray()
                        if samples.ndim > 1:
                            samples = samples.reshape(-1)
                        wav_file.writeframes(np.asarray(samples, dtype=np.int16).tobytes())

            for resampled_frame in resampler.resample(None):
                samples = resampled_frame.to_ndarray()
                if samples.ndim > 1:
                    samples = samples.reshape(-1)
                wav_file.writeframes(np.asarray(samples, dtype=np.int16).tobytes())
    except av.AVError as exc:
        raise RuntimeError(f"PyAV 提取音频失败: {exc}") from exc
    finally:
        container.close()


def transcribe_video(
    video_file: str,
    model: str = "faster-whisper-tiny",
    device: str = "cpu",
    compute_type: str = "int8",
    language: str | None = None,
    beam_size: int = 5,
    keep_audio: bool = False,
) -> str:
    video_path = Path(video_file)
    if not video_path.exists():
        raise FileNotFoundError(f"视频文件不存在: {video_file}")

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp_audio_path = Path(tf.name)

    try:
        extract_audio_from_video(video_path, tmp_audio_path)
        result = transcribe_audio(
            str(tmp_audio_path),
            model_name=model,
            device=device,
            compute_type=compute_type,
            language=language,
            beam_size=beam_size,
        )
        return result
    finally:
        if not keep_audio and tmp_audio_path.exists():
            try:
                tmp_audio_path.unlink()
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="从视频中提取音频并本地转写")
    parser.add_argument(
        "video_file",
        nargs="?",
        default=str(DEFAULT_VIDEO_FILE),
        help="视频文件路径，默认使用同目录下的 video.mp4",
    )
    parser.add_argument("--model", default="faster-whisper-tiny", help="模型名或本地模型目录，默认 faster-whisper-tiny")
    parser.add_argument("--device", default="cpu", help="运行设备，默认 cpu")
    parser.add_argument("--compute-type", default="int8", help="推理精度，默认 int8")
    parser.add_argument("--language", default=None, help="音频语言，例如 zh、en；不填则自动检测")
    parser.add_argument("--beam-size", type=int, default=5, help="解码 beam size，默认 5")
    parser.add_argument("--keep-audio", action="store_true", help="保留临时提取的音频文件，便于调试")
    args = parser.parse_args()

    reply = transcribe_video(
        args.video_file,
        model=args.model,
        device=args.device,
        compute_type=args.compute_type,
        language=args.language,
        beam_size=args.beam_size,
        keep_audio=args.keep_audio,
    )
    print(reply)


if __name__ == "__main__":
    main()
