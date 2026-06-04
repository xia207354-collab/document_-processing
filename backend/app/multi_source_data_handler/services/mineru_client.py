from __future__ import annotations

import logging
from typing import Any, BinaryIO

import requests

from core.conf import settings


logger = logging.getLogger(__name__)


class MineruApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "MINERU_API_ERROR",
        status_code: int = 502,
        trace_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.trace_id = trace_id


class MineruClient:
    FILE_URLS_BATCH_SUFFIX = "/file-urls/batch"

    def __init__(self, api_token: str | None = None) -> None:
        token = api_token or settings.MINERU_API_TOKEN
        self.extract_task_url = settings.Mineru_BASE_URL_Extract_Task
        self.file_urls_batch_url = settings.Mineru_BASE_URL_File_Urls_Batch
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def submit_url_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        logger.info(
            "提交 MinerU URL 解析任务: source=%s model=%s",
            payload.get("url"),
            payload.get("model_version"),
        )
        return self._request_json("POST", self.extract_task_url, json=payload)

    def create_file_upload_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        files = payload.get("files", [])
        logger.info(
            "申请 MinerU 文件上传地址: file_count=%s model=%s first_file=%s",
            len(files),
            payload.get("model_version"),
            files[0].get("name") if files else None,
        )
        return self._request_json("POST", self.file_urls_batch_url, json=payload)

    def get_task_result(self, task_id: str) -> dict[str, Any]:
        return self._request_json("GET", f"{self.extract_task_url}/{task_id}")

    def get_batch_result(self, batch_id: str) -> dict[str, Any]:
        return self._request_json("GET", f"{self._batch_result_base_url()}/{batch_id}")

    def upload_file_stream(
        self,
        upload_url: str,
        file_stream: BinaryIO,
        *,
        file_name: str,
        file_size: int | None = None,
    ) -> None:
        logger.info(
            "开始上传文件到 MinerU: file=%s size_mb=%.2f",
            file_name,
            (file_size or 0) / (1024 * 1024),
        )
        try:
            response = requests.put(upload_url, data=file_stream, timeout=(30, 300))
        except requests.RequestException as exc:
            raise MineruApiError(f"Failed to upload file to MinerU: {exc}") from exc

        if response.status_code != 200:
            raise MineruApiError(
                f"MinerU upload failed with HTTP {response.status_code}: {response.text}",
            )
        logger.info("文件上传完成: file=%s", file_name)

    def download_file_bytes(self, url: str) -> bytes:
        logger.info("开始下载 MinerU 结果: url=%s", url)
        try:
            response = requests.get(url, timeout=(30, 300))
            response.raise_for_status()
        except requests.RequestException as exc:
            raise MineruApiError(f"Failed to download MinerU result: {exc}") from exc

        logger.info("MinerU 结果下载完成: size_mb=%.2f", len(response.content) / (1024 * 1024))
        return response.content

    def _batch_result_base_url(self) -> str:
        if self.file_urls_batch_url.endswith(self.FILE_URLS_BATCH_SUFFIX):
            return self.file_urls_batch_url.removesuffix(self.FILE_URLS_BATCH_SUFFIX) + (
                "/extract-results/batch"
            )
        raise MineruApiError(
            "MinerU batch endpoint is misconfigured.",
            code="MINERU_CONFIG_ERROR",
            status_code=500,
        )

    def _request_json(
        self,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        try:
            response = requests.request(
                method=method,
                url=url,
                headers=self.headers,
                timeout=30,
                **kwargs,
            )
        except requests.RequestException as exc:
            logger.exception("MinerU 请求异常: method=%s url=%s", method, url)
            raise MineruApiError(f"MinerU request failed: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            logger.error(
                "MinerU 返回非 JSON 响应: method=%s url=%s status=%s",
                method,
                url,
                response.status_code,
            )
            raise MineruApiError(
                f"MinerU returned a non-JSON response with HTTP {response.status_code}.",
                status_code=502,
            ) from exc

        if response.status_code >= 400:
            logger.error(
                "MinerU HTTP 错误: method=%s url=%s status=%s trace_id=%s msg=%s",
                method,
                url,
                response.status_code,
                payload.get("trace_id"),
                payload.get("msg"),
            )
            raise MineruApiError(
                payload.get("msg") or f"MinerU returned HTTP {response.status_code}.",
                status_code=response.status_code if response.status_code < 500 else 502,
                trace_id=payload.get("trace_id"),
            )

        if payload.get("code") != 0:
            logger.error(
                "MinerU API 业务错误: method=%s url=%s code=%s trace_id=%s msg=%s",
                method,
                url,
                payload.get("code"),
                payload.get("trace_id"),
                payload.get("msg"),
            )
            raise MineruApiError(
                payload.get("msg") or "MinerU API returned an error.",
                trace_id=payload.get("trace_id"),
            )

        return payload
