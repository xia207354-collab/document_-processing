"""
简化的图像检查工具类
Simplified Image Inspection Tool Class
"""

from __future__ import annotations

import base64
import mimetypes
import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

# Add the backend directory to Python path to find the core module
current_file = Path(__file__)
backend_dir = current_file.resolve().parents[4]  # Go up to backend directory
sys.path.insert(0, str(backend_dir))

from core.conf import settings


class VisualInspectorTool:
    def __init__(self, text_limit: int = 1000):
        """
        初始化图像检查工具
        Initialize the image inspection tool

        Args:
            text_limit (int): 文本长度限制，默认为1000
        """
        self.text_limit = text_limit
        self.api_key = settings.OPENAI_KEY
        self.base_url = settings.OPENAI_BASE_URL.rstrip("/")
        self.vlm = "gpt-4-turbo"
        self.supported_formats = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}

    def _validate_file_type(self, file_path: str):
        ext = Path(file_path).suffix.lower()
        if ext not in self.supported_formats:
            raise ValueError("不支持的文件类型。请使用适当的工具处理文本/音频文件。")

    def _resize_image(self, image_path: str) -> str:
        img = Image.open(image_path)
        width, height = img.size
        new_w = max(1, int(width / 2))
        new_h = max(1, int(height / 2))
        img = img.resize((new_w, new_h))

        suffix = Path(image_path).suffix or ".png"
        fd, temp_path = tempfile.mkstemp(prefix="paperagent_resized_", suffix=suffix)
        os.close(fd)
        img.save(temp_path)
        return temp_path

    def _download_image(self, image_url: str) -> str:
        response = self._request_with_retry(
            "GET",
            image_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            },
            stream=True,
            timeout=(10, 60),
        )

        content_type = response.headers.get("content-type", "")
        extension = mimetypes.guess_extension(content_type)
        if extension is None or extension == ".jpe":
            extension = ".jpg"

        fd, temp_path = tempfile.mkstemp(
            prefix="paperagent_download_", suffix=extension
        )
        os.close(fd)

        with open(temp_path, "wb") as fh:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    fh.write(chunk)

        return temp_path

    def _encode_image(self, image_path: str) -> str:
        with open(image_path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode("utf-8")

    def _request_with_retry(
        self, method: str, url: str, retries: int = 2, **kwargs
    ) -> requests.Response:
        last_exc: Exception | None = None
        for _ in range(retries + 1):
            try:
                response = requests.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except Exception as exc:
                last_exc = exc
        raise RuntimeError(f"请求失败: {last_exc}")

    def _process_image_with_gpt(
        self, file_path: str, question: Optional[str] = None
    ) -> str:
        if not question:
            question = "请为这张图片写一段详细的中文描述。"

        cleanup_paths: list[str] = []
        local_path = file_path
        if file_path.startswith("http"):
            local_path = self._download_image(file_path)
            cleanup_paths.append(local_path)

        self._validate_file_type(local_path)

        try:
            mime_type, _ = mimetypes.guess_type(local_path)
            if not mime_type:
                mime_type = "image/png"

            active_path = local_path
            for _ in range(4):
                base64_image = self._encode_image(active_path)
                payload = {
                    "model": self.vlm,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": question},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:{mime_type};base64,{base64_image}"
                                    },
                                },
                            ],
                        }
                    ],
                    "max_tokens": self.text_limit,
                }

                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                }

                try:
                    response = requests.post(
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=payload,
                        timeout=(15, 180),
                    )
                    response.raise_for_status()
                    return response.json()["choices"][0]["message"]["content"]
                except requests.exceptions.HTTPError as e:
                    if response.status_code == 413:
                        resized = self._resize_image(active_path)
                        cleanup_paths.append(resized)
                        active_path = resized
                        mime_type, _ = mimetypes.guess_type(active_path)
                        if not mime_type:
                            mime_type = "image/png"
                        continue
                    raise RuntimeError(f"API 请求失败: {str(e)}") from e

            raise RuntimeError("图像多次缩放后仍超过接口限制")
        finally:
            for tmp in cleanup_paths:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass

    def analyze_image(self, file_path: str, question: Optional[str] = None) -> str:
        """
        公共方法：分析图像
        Public method: Analyze image

        Args:
            file_path (str): 图像文件路径或URL
            question (str, optional): 自定义问题，默认为基本描述

        Returns:
            str: 分析结果
        """
        return self._process_image_with_gpt(file_path, question)
