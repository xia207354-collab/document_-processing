from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class MineruUrlParseRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    url: HttpUrl = Field(description="要解析的远程文档地址。")
    model_version: Literal["pipeline", "vlm", "MinerU-HTML"] = Field(
        default="vlm",
        description=(
            "MinerU 模型版本。"
            "pipeline 表示传统解析流程，通常更轻量；"
            "vlm 表示视觉语言模型，普通 PDF、图片、复杂版面文档优先推荐；"
            "MinerU-HTML 仅用于 HTML 源文档。"
        ),
    )
    language: str = Field(default="ch", description="文档主要语言，中文文档使用 ch。")
    enable_table: bool = Field(
        default=True,
        description="是否启用表格识别。",
    )
    enable_formula: bool = Field(
        default=True,
        description="是否启用公式识别。",
    )
    is_ocr: bool = Field(
        default=False,
        description="是否启用 OCR。扫描件或图片型 PDF 可开启。",
    )
    page_ranges: str | None = Field(
        default=None,
        description='按页范围解析，例如 "1-3" 或 "2,4-6"；不传时默认解析全部页。',
    )
    no_cache: bool = Field(
        default=False,
        description="URL 解析时是否跳过 MinerU 缓存并强制拉取最新内容。",
    )
    cache_tolerance: int = Field(
        default=900,
        description="URL 缓存容忍时间，单位秒；仅在 no_cache=false 时生效。",
    )
    enhance_images: bool = Field(
        default=True,
        description="是否在 Markdown 生成后执行图片增强。",
    )
    enhance_tables: bool = Field(
        default=True,
        description="是否在 Markdown 生成后执行表格增强。",
    )
    enhance_code: bool = Field(
        default=True,
        description="是否在 Markdown 生成后执行代码增强。",
    )


class ParseMeta(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    source_type: Literal["url", "file", "audio", "video"]
    source_name: str
    model_version: str
    mineru_state: str
    output_path: str | None = None
    trace_id: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ParseError(BaseModel):
    code: str
    message: str


class MarkdownParseResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    success: bool
    task_id: str | None = None
    batch_id: str | None = None
    markdown: str | None = None
    meta: ParseMeta
    error: ParseError | None = None


class BatchParseResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    success: bool
    total: int
    completed: int
    failed: int
    results: list[MarkdownParseResponse]
    errors: list[ParseError] | None = None
