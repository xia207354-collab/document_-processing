from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
import re
import sys
from typing import Any

try:
    from .visual_inspector_tool import VisualInspectorTool
except ImportError:
    current_file = Path(__file__).resolve()
    backend_dir = current_file.parents[4]
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from app.multi_source_data_handler.services.enhance.visual_inspector_tool import (
        VisualInspectorTool,
    )

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BLANK_LINE_RE = re.compile(r"\r?\n\s*\r?\n")
_ENHANCEMENT_BLOCK_RE = re.compile(
    r"\n*<!-- image-enhance:start -->[\s\S]*?<!-- image-enhance:end -->\n*",
    re.IGNORECASE,
)
_REFERENCE_HINTS = (
    "figure",
    "fig",
    "image",
    "diagram",
    "chart",
    "plot",
    "screenshot",
    "illustration",
    "shown",
    "showing",
    "below",
    "above",
    "following",
    "see",
    "\u56fe",
    "\u4e0b\u56fe",
    "\u4e0a\u56fe",
    "\u5982\u56fe",
    "\u622a\u56fe",
    "\u793a\u610f\u56fe",
)


@dataclass(slots=True)
class MarkdownBlock:
    block_type: str
    text: str
    start: int
    end: int
    order: int
    normalized_text: str


@dataclass(slots=True)
class ImageOccurrence:
    occurrence_id: str
    raw_markdown: str
    alt_text: str
    source: str
    start: int
    end: int
    block_order: int


@dataclass(slots=True)
class ImageContext:
    document_title: str
    section_title: str
    before_text: str
    after_text: str
    reference_text: str
    output_language: str


class MarkdownImageEnhanceService:
    def __init__(
        self,
        text_limit: int = 900,
        context_char_limit: int = 600,
        max_images_per_run: int | None = None,
    ) -> None:
        self.visual_tool = VisualInspectorTool(text_limit=text_limit)
        self.context_char_limit = max(200, context_char_limit)
        self.max_images_per_run = max_images_per_run

    def enhance_markdown(
        self,
        md_path: str,
        output_path: str | None = None,
        in_place: bool = False,
        replace_existing: bool = True,
    ) -> dict[str, Any]:
        source_path = Path(md_path).expanduser().resolve()
        if not source_path.exists():
            raise FileNotFoundError(f"Markdown file not found: {source_path}")
        if not source_path.is_file():
            raise ValueError(f"Markdown path is not a file: {source_path}")

        original_text = source_path.read_text(encoding="utf-8").lstrip("\ufeff")
        newline = self._detect_newline(original_text)
        working_text = (
            self._strip_existing_enhancements(original_text)
            if replace_existing
            else original_text
        )

        output_language = self._detect_output_language(original_text)

        blocks = self._parse_blocks(working_text)
        images = self._extract_images(working_text, blocks)
        if self.max_images_per_run is not None:
            images = images[: self.max_images_per_run]

        cache: dict[str, dict[str, str]] = {}
        results: list[dict[str, Any]] = []

        for image in images:
            context = self._collect_context(
                source_path=source_path,
                blocks=blocks,
                image=image,
                output_language=output_language,
            )
            result = self._enhance_single_image(
                source_path=source_path,
                image=image,
                context=context,
                cache=cache,
            )
            results.append(result)

        enhanced_text = self._render_enhanced_markdown(
            text=working_text,
            images=images,
            results=results,
            newline=newline,
        )

        destination = self._resolve_output_path(
            source_path=source_path,
            output_path=output_path,
            in_place=in_place,
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(enhanced_text, encoding="utf-8", newline="")

        success_count = sum(1 for item in results if item["status"] == "enhanced")
        failed_count = sum(1 for item in results if item["status"] == "failed")

        return {
            "source_path": str(source_path),
            "output_path": str(destination),
            "total_images": len(images),
            "enhanced": success_count,
            "failed": failed_count,
            "replaced_existing_blocks": replace_existing,
            "items": results,
        }

    @staticmethod
    def _detect_newline(text: str) -> str:
        if "\r\n" in text:
            return "\r\n"
        return "\n"

    @staticmethod
    def _strip_existing_enhancements(text: str) -> str:
        stripped = _ENHANCEMENT_BLOCK_RE.sub("\n\n", text)
        return stripped.lstrip("\ufeff")

    def _parse_blocks(self, text: str) -> list[MarkdownBlock]:
        blocks: list[MarkdownBlock] = []
        cursor = 0
        order = 0

        for match in _BLANK_LINE_RE.finditer(text):
            chunk = text[cursor : match.start()]
            if chunk.strip():
                blocks.append(self._make_block(chunk, cursor, match.start(), order))
                order += 1
            cursor = match.end()

        tail = text[cursor:]
        if tail.strip():
            blocks.append(self._make_block(tail, cursor, len(text), order))

        return blocks

    def _make_block(
        self, chunk: str, start: int, end: int, order: int
    ) -> MarkdownBlock:
        stripped = chunk.strip()
        heading = self._extract_heading_text(stripped)
        block_type = "heading" if heading else "text"
        normalized = self._normalize_text(heading or stripped)
        return MarkdownBlock(
            block_type=block_type,
            text=chunk,
            start=start,
            end=end,
            order=order,
            normalized_text=normalized,
        )

    def _extract_images(
        self,
        text: str,
        blocks: list[MarkdownBlock],
    ) -> list[ImageOccurrence]:
        images: list[ImageOccurrence] = []
        idx = 0
        order = 1
        while True:
            bang = text.find("![", idx)
            if bang < 0:
                break
            alt_end = self._find_closing_bracket(text, bang + 2, "]")
            if alt_end < 0 or alt_end + 1 >= len(text) or text[alt_end + 1] != "(":
                idx = bang + 2
                continue

            inner, close_paren = self._read_parenthesized(text, alt_end + 2)
            if close_paren < 0:
                idx = bang + 2
                continue

            source = self._parse_image_source(inner)
            if not source:
                idx = close_paren + 1
                continue

            block_order = self._block_order_for_offset(blocks, bang)
            images.append(
                ImageOccurrence(
                    occurrence_id=f"img-{order}",
                    raw_markdown=text[bang : close_paren + 1],
                    alt_text=text[bang + 2 : alt_end],
                    source=source,
                    start=bang,
                    end=close_paren + 1,
                    block_order=block_order,
                )
            )
            order += 1
            idx = close_paren + 1

        return images

    @staticmethod
    def _find_closing_bracket(text: str, start: int, closing: str) -> int:
        i = start
        while i < len(text):
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == closing:
                return i
            i += 1
        return -1

    @staticmethod
    def _read_parenthesized(text: str, start: int) -> tuple[str, int]:
        depth = 1
        i = start
        in_angle = False

        while i < len(text):
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "<":
                in_angle = True
            elif ch == ">" and in_angle:
                in_angle = False
            elif not in_angle:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        return text[start:i], i
            i += 1

        return "", -1

    @staticmethod
    def _parse_image_source(inner: str) -> str:
        stripped = inner.strip()
        if not stripped:
            return ""
        if stripped.startswith("<"):
            close = stripped.find(">")
            if close > 1:
                return stripped[1:close].strip()

        title_match = re.match(
            r'^(?P<src>\S+)(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*$', stripped
        )
        if title_match:
            return title_match.group("src").strip()
        return stripped.split()[0].strip()

    @staticmethod
    def _block_order_for_offset(blocks: list[MarkdownBlock], offset: int) -> int:
        for block in blocks:
            if block.start <= offset <= block.end:
                return block.order
        return -1

    def _collect_context(
        self,
        source_path: Path,
        blocks: list[MarkdownBlock],
        image: ImageOccurrence,
        output_language: str,
    ) -> ImageContext:
        document_title = self._document_title(source_path, blocks)
        section_title = (
            self._nearest_heading(blocks, image.block_order) or document_title
        )
        before_text = self._neighbor_text(blocks, image.block_order, direction=-1)
        after_text = self._neighbor_text(blocks, image.block_order, direction=1)
        reference_text = self._reference_text(
            blocks=blocks,
            image=image,
            before_text=before_text,
            after_text=after_text,
        )
        return ImageContext(
            document_title=document_title,
            section_title=section_title,
            before_text=before_text,
            after_text=after_text,
            reference_text=reference_text,
            output_language=output_language,
        )

    def _document_title(self, source_path: Path, blocks: list[MarkdownBlock]) -> str:
        for block in blocks:
            if block.block_type == "heading":
                heading = self._extract_heading_text(block.text.strip())
                if heading:
                    return heading
        return source_path.stem

    def _nearest_heading(self, blocks: list[MarkdownBlock], block_order: int) -> str:
        for idx in range(min(block_order, len(blocks) - 1), -1, -1):
            block = blocks[idx]
            if block.block_type != "heading":
                continue
            heading = self._extract_heading_text(block.text.strip())
            if heading:
                return heading
        return ""

    def _neighbor_text(
        self, blocks: list[MarkdownBlock], block_order: int, direction: int
    ) -> str:
        idx = block_order + direction
        while 0 <= idx < len(blocks):
            block = blocks[idx]
            if block.block_type == "text":
                cleaned = self._clean_block_text(block.text)
                if cleaned:
                    return self._truncate(cleaned, self.context_char_limit)
            idx += direction
        return ""

    def _reference_text(
        self,
        blocks: list[MarkdownBlock],
        image: ImageOccurrence,
        before_text: str,
        after_text: str,
    ) -> str:
        alt_norm = self._normalize_text(image.alt_text)
        stem_norm = self._normalize_text(Path(image.source).stem)
        stem_tokens = {
            token
            for token in re.split(r"[^a-z0-9\u4e00-\u9fff]+", stem_norm)
            if len(token) >= 3
        }

        best_score = 0
        best_text = ""

        for block in blocks:
            if block.order == image.block_order or block.block_type != "text":
                continue

            distance = abs(block.order - image.block_order)
            if distance > 6:
                continue

            cleaned = self._clean_block_text(block.text)
            if not cleaned:
                continue

            normalized = self._normalize_text(cleaned)
            score = max(0, 8 - distance)

            if alt_norm and alt_norm in normalized:
                score += 12
            if stem_tokens and any(token in normalized for token in stem_tokens):
                score += 8
            if any(hint in normalized for hint in _REFERENCE_HINTS):
                score += 4
            if distance <= 1:
                score += 3

            if score > best_score:
                best_score = score
                best_text = cleaned

        if best_text:
            return self._truncate(best_text, self.context_char_limit)

        for fallback in (before_text, after_text):
            if not fallback:
                continue
            normalized = self._normalize_text(fallback)
            if any(hint in normalized for hint in _REFERENCE_HINTS):
                return self._truncate(fallback, self.context_char_limit)
        return ""

    def _enhance_single_image(
        self,
        source_path: Path,
        image: ImageOccurrence,
        context: ImageContext,
        cache: dict[str, dict[str, str]],
    ) -> dict[str, Any]:
        resolved_source, source_kind = self._resolve_image_source(
            source_path, image.source
        )
        cache_key = self._cache_key(resolved_source, source_kind)

        if cache_key in cache:
            cached = dict(cache[cache_key])
            cached["occurrence_id"] = image.occurrence_id
            cached["source"] = image.source
            cached["resolved_source"] = resolved_source
            cached["cached"] = True
            return cached

        result: dict[str, Any] = {
            "occurrence_id": image.occurrence_id,
            "source": image.source,
            "resolved_source": resolved_source,
            "status": "failed",
            "cached": False,
            "enhancement_markdown": "",
            "error": "",
        }

        try:
            if source_kind == "local" and not Path(resolved_source).exists():
                raise FileNotFoundError(f"image file not found: {resolved_source}")

            prompt = self._build_prompt(image=image, context=context)
            for attempt in range(3):
                try:
                    raw_response = self.visual_tool.analyze_image(
                        resolved_source, question=prompt
                    )
                    enhancement_markdown = self._format_enhancement_block(raw_response)
                    result.update(
                        {
                            "status": "enhanced",
                            "enhancement_markdown": enhancement_markdown,
                            "error": "",
                        }
                    )
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    prompt = self._build_prompt(image=image, context=context) + (
                        "\n\n[系统提示] 上次尝试失败。"
                        "你必须按照上述指定格式提供完整回复。"
                    )
        except Exception as exc:
            result["error"] = str(exc)

        cache[cache_key] = {
            "status": result["status"],
            "enhancement_markdown": result["enhancement_markdown"],
            "error": result["error"],
        }
        return result

    @staticmethod
    def _resolve_image_source(source_path: Path, image_source: str) -> tuple[str, str]:
        if image_source.lower().startswith(("http://", "https://")):
            return image_source, "remote"

        candidate = Path(image_source)
        if candidate.is_absolute():
            return str(candidate), "local"
        return str((source_path.parent / candidate).resolve()), "local"

    @staticmethod
    def _cache_key(resolved_source: str, source_kind: str) -> str:
        if source_kind == "remote":
            return f"remote:{resolved_source.strip()}"
        return f"local:{Path(resolved_source).resolve()}".lower()

    def _build_prompt(self, image: ImageOccurrence, context: ImageContext) -> str:
        source_name = Path(image.source).name or image.source
        if context.output_language == "zh":
            language_instruction = (
                "语言要求：\n"
                "- 本文档是中文文档。\n"
                "- 所有回复内容必须使用简体中文。\n"
                "- 章节标签（视觉摘要、文档角色、上下文联系、增强摘要）作为结构标签可保留，但其正文内容必须为中文。"
            )
        else:
            language_instruction = (
                "CRITICAL LANGUAGE REQUIREMENT:\n"
                "- This document is written in English.\n"
                "- You MUST write ALL response content in English."
            )
        parts = [
            "你正在分析一张嵌入在 Markdown 文档中的图片。",
            "",
            "文档上下文：",
            f"- 文档标题: {context.document_title or '无'}",
            f"- 所在章节: {context.section_title or '无'}",
            f"- 图片替代文本: {image.alt_text.strip() or '无'}",
            f"- 图片来源: {source_name}",
            f"- 引用文本: {context.reference_text or '无'}",
            f"- 图片前文: {context.before_text or '无'}",
            f"- 图片后文: {context.after_text or '无'}",
            "",
            "任务：",
            "1. 描述图片中可见的内容。",
            "2. 解释此图片在当前 Markdown 文档中可能扮演的角色。",
            "3. 尽可能将图片与上下文文本联系起来。",
            "4. 写出简洁的增强摘要，适合重新嵌入到 Markdown 文档中。",
            "",
            "要求：",
            "- 基于图片内容和提供的文本上下文进行分析。",
            "- 不要假设文档是科学论文。",
            "- 不要超出合理推断范围进行猜测。",
            "- 如果图片是图表，提及可见的比较或趋势。",
            "- 如果图片是截图，解释可见的界面或捕获的内容。",
            "- 如果图片是示意图，解释结构、组件或流程。",
            language_instruction,
            "- 输出纯文本，严格使用以下章节格式：",
            "视觉摘要：",
            "文档角色：",
            "上下文联系：",
            "增强摘要：",
        ]
        return "\n".join(parts)

    def _format_enhancement_block(self, raw_response: str) -> str:
        text = (raw_response or "").strip()
        if not text:
            raise ValueError("empty image enhancement response")

        lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
        compact_lines: list[str] = []
        previous_blank = False
        for line in lines:
            blank = not line.strip()
            if blank and previous_blank:
                continue
            compact_lines.append(line)
            previous_blank = blank

        body = "\n".join(compact_lines).strip()
        if not body:
            raise ValueError("empty image enhancement response")

        return "<!-- image-enhance:start -->\n" f"{body}\n" "<!-- image-enhance:end -->"

    def _render_enhanced_markdown(
        self,
        text: str,
        images: list[ImageOccurrence],
        results: list[dict[str, Any]],
        newline: str,
    ) -> str:
        result_map = {item["occurrence_id"]: item for item in results}
        chunks: list[str] = []
        cursor = 0

        for image in images:
            chunks.append(text[cursor : image.end])
            info = result_map.get(image.occurrence_id, {})
            status = info.get("status", "failed")
            block = info.get("enhancement_markdown", "")
            error = str(info.get("error", "") or "").strip()

            if status == "enhanced" and block:
                inserted = block
            else:
                inserted = (
                    "<!-- image-enhance:start -->\n"
                    f"图片增强失败: {error or '未知错误'}\n"
                    "<!-- image-enhance:end -->"
                )

            chunks.append(f"{newline}{newline}{inserted}")
            cursor = image.end

        chunks.append(text[cursor:])
        return "".join(chunks)

    @staticmethod
    def _resolve_output_path(
        source_path: Path,
        output_path: str | None,
        in_place: bool,
    ) -> Path:
        if in_place:
            return source_path
        if output_path:
            return Path(output_path).expanduser().resolve()
        return source_path.with_name(
            f"{source_path.stem}.image_enhanced{source_path.suffix}"
        )

    @staticmethod
    def _extract_heading_text(text: str) -> str:
        match = _HEADING_RE.match(text)
        if not match:
            return ""
        return match.group(2).strip()

    @staticmethod
    def _clean_block_text(text: str) -> str:
        lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
        cleaned = " ".join(line for line in lines if line)
        return cleaned.strip()

    @staticmethod
    def _normalize_text(text: str) -> str:
        compact = " ".join((text or "").strip().lower().split())
        return compact

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    @staticmethod
    def _detect_output_language(text: str) -> str:
        """Detect output language from the full markdown document text.

        Uses only a Chinese-character count threshold (>= 20), without comparing
        against Latin characters.  This avoids misclassifying Chinese-language
        technical articles that contain large code blocks as English.
        """
        if not text:
            return "en"
        chinese_chars = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        if chinese_chars >= 20:
            return "zh"
        return "en"


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="增强 Markdown 中的图片说明，生成带图片增强说明的新 Markdown 文件。"
    )
    parser.add_argument(
        "md_path",
        help="待增强的 Markdown 文件路径，例如 data/{task_id}/full.md",
    )
    parser.add_argument(
        "--output-path",
        dest="output_path",
        default=None,
        help="增强后 Markdown 的输出路径。默认生成同目录下的 *.image_enhanced.md",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="直接覆盖原始 Markdown 文件。",
    )
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="保留已有图片增强块，不先清理旧结果。",
    )
    parser.add_argument(
        "--text-limit",
        type=int,
        default=900,
        help="单张图片视觉模型返回文本的最大 token 限制。",
    )
    parser.add_argument(
        "--context-char-limit",
        type=int,
        default=600,
        help="提取给视觉模型的前后文最大字符数。",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        default=None,
        help="本次最多处理的图片数量，默认处理全部图片。",
    )
    return parser


def main() -> None:
    args = _build_arg_parser().parse_args()

    service = MarkdownImageEnhanceService(
        text_limit=args.text_limit,
        context_char_limit=args.context_char_limit,
        max_images_per_run=args.max_images,
    )

    result = service.enhance_markdown(
        md_path=args.md_path,
        output_path=args.output_path,
        in_place=args.in_place,
        replace_existing=not args.keep_existing,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

# python backend/app/multi_source_data_handler/services/enhance/md_image_enhance_service.py ` "backend/app/multi_source_data_handler/data/be9d66f7-ddf2-40b3-9530-b7bfc528617d/full.md" `--output-path "backend/app/multi_source_data_handler/data/be9d66f7-ddf2-40b3-9530-b7bfc528617d/full.enhanced.md"
# python backend/app/multi_source_data_handler/services/enhance/md_image_enhance_service.py "backend\app\multi_source_data_handler\data\605e8e8f-7db8-4b3c-96a1-0edb5fb34e84\full.md"
