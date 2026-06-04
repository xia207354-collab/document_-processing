from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

try:
    from core.conf import settings
except ImportError:
    current_file = Path(__file__).resolve()
    backend_dir = current_file.parents[4]
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from core.conf import settings


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BLANK_LINE_RE = re.compile(r"\r?\n\s*\r?\n")
_ENHANCEMENT_BLOCK_RE = re.compile(
    r"\n*<!-- table-enhance:start -->[\s\S]*?<!-- table-enhance:end -->\n*",
    re.IGNORECASE,
)
_HTML_TABLE_RE = re.compile(r"<table\b[\s\S]*?</table>", re.IGNORECASE)
_HTML_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_HTML_CELL_RE = re.compile(r"<(td|th)\b[^>]*>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_HTML_CAPTION_RE = re.compile(
    r"<caption\b[^>]*>(.*?)</caption>", re.IGNORECASE | re.DOTALL
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MARKDOWN_ALIGN_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_TABLE_CAPTION_RE = re.compile(
    r"^\s*(?:table|tab\.?|tbl\.?|表格|表)\s*[\dA-Za-z\-\.]*\s*[:：.\-]?\s*.+$",
    re.IGNORECASE,
)
_TABLE_REFERENCE_HINTS = (
    "table",
    "tables",
    "tab.",
    "tbl.",
    "column",
    "columns",
    "row",
    "rows",
    "metric",
    "metrics",
    "result",
    "results",
    "comparison",
    "dataset",
    "benchmark",
    "ablation",
    "表",
    "表格",
    "如下表",
    "上表",
    "下表",
    "指标",
    "结果",
    "对比",
    "消融",
    "数据集",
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
class TableOccurrence:
    occurrence_id: str
    raw_table: str
    table_format: str
    start: int
    end: int
    block_order: int


@dataclass(slots=True)
class TableContext:
    document_title: str
    section_title: str
    caption_text: str
    before_text: str
    after_text: str
    reference_text: str
    output_language: str


class MarkdownTableEnhanceService:
    def __init__(
        self,
        text_limit: int = 1200,
        context_char_limit: int = 800,
        max_tables_per_run: int | None = None,
        max_table_chars: int = 5000,
        max_rows: int = 12,
        max_cols: int = 8,
        model: str = "gpt-4-turbo",
    ) -> None:
        self.text_limit = max(400, text_limit)
        self.context_char_limit = max(200, context_char_limit)
        self.max_tables_per_run = max_tables_per_run
        self.max_table_chars = max(1000, max_table_chars)
        self.max_rows = max(3, max_rows)
        self.max_cols = max(2, max_cols)
        self.model = model
        self.api_key = settings.OPENAI_KEY
        self.base_url = settings.OPENAI_BASE_URL.rstrip("/")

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
        tables = self._extract_tables(working_text, blocks)
        if self.max_tables_per_run is not None:
            tables = tables[: self.max_tables_per_run]

        cache: dict[str, dict[str, Any]] = {}
        results: list[dict[str, Any]] = []

        for table in tables:
            context = self._collect_context(
                source_path=source_path,
                blocks=blocks,
                table=table,
                output_language=output_language,
            )
            parsed_table = self._parse_table(table)
            result = self._enhance_single_table(
                table=table,
                context=context,
                parsed_table=parsed_table,
                cache=cache,
            )
            results.append(result)

        enhanced_text = self._render_enhanced_markdown(
            text=working_text,
            tables=tables,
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

        return {
            "source_path": str(source_path),
            "output_path": str(destination),
            "total_tables": len(tables),
            "enhanced": sum(1 for item in results if item["status"] == "enhanced"),
            "failed": sum(1 for item in results if item["status"] == "failed"),
            "replaced_existing_blocks": replace_existing,
            "items": results,
        }

    @staticmethod
    def _detect_newline(text: str) -> str:
        return "\r\n" if "\r\n" in text else "\n"

    @staticmethod
    def _strip_existing_enhancements(text: str) -> str:
        return _ENHANCEMENT_BLOCK_RE.sub("\n\n", text).lstrip("\ufeff")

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

    def _extract_tables(
        self, text: str, blocks: list[MarkdownBlock]
    ) -> list[TableOccurrence]:
        tables: list[TableOccurrence] = []
        order = 1

        html_tables = self._extract_html_tables(text, blocks)
        for table in html_tables:
            table.occurrence_id = f"table-{order}"
            tables.append(table)
            order += 1

        markdown_tables = self._extract_markdown_tables(text, blocks, html_tables)
        for table in markdown_tables:
            table.occurrence_id = f"table-{order}"
            tables.append(table)
            order += 1

        tables.sort(key=lambda item: item.start)
        for index, table in enumerate(tables, start=1):
            table.occurrence_id = f"table-{index}"
        return tables

    def _extract_html_tables(
        self, text: str, blocks: list[MarkdownBlock]
    ) -> list[TableOccurrence]:
        tables: list[TableOccurrence] = []
        for match in _HTML_TABLE_RE.finditer(text):
            start, end = match.span()
            tables.append(
                TableOccurrence(
                    occurrence_id="",
                    raw_table=match.group(0),
                    table_format="html",
                    start=start,
                    end=end,
                    block_order=self._block_order_for_offset(blocks, start),
                )
            )
        return tables

    def _extract_markdown_tables(
        self,
        text: str,
        blocks: list[MarkdownBlock],
        existing_html_tables: list[TableOccurrence],
    ) -> list[TableOccurrence]:
        lines = text.splitlines(keepends=True)
        if not lines:
            return []

        line_offsets: list[int] = []
        cursor = 0
        for line in lines:
            line_offsets.append(cursor)
            cursor += len(line)

        occupied_ranges = [(item.start, item.end) for item in existing_html_tables]
        tables: list[TableOccurrence] = []
        i = 0
        while i < len(lines):
            if i + 1 >= len(lines):
                break
            if not self._is_markdown_table_header(lines[i], lines[i + 1]):
                i += 1
                continue

            start = line_offsets[i]
            if self._is_range_overlapping(
                start, start + len(lines[i]), occupied_ranges
            ):
                i += 1
                continue

            start_idx = i
            j = i + 2
            while j < len(lines):
                stripped = lines[j].strip()
                if not stripped or "|" not in stripped:
                    break
                if self._is_range_overlapping(
                    line_offsets[j],
                    line_offsets[j] + len(lines[j]),
                    occupied_ranges,
                ):
                    break
                j += 1

            end = line_offsets[j] if j < len(line_offsets) else len(text)
            tables.append(
                TableOccurrence(
                    occurrence_id="",
                    raw_table="".join(lines[start_idx:j]),
                    table_format="markdown",
                    start=start,
                    end=end,
                    block_order=self._block_order_for_offset(blocks, start),
                )
            )
            i = j

        return tables

    @staticmethod
    def _is_markdown_table_header(header_line: str, separator_line: str) -> bool:
        header = header_line.strip()
        separator = separator_line.strip()
        return "|" in header and bool(_MARKDOWN_ALIGN_RE.match(separator))

    @staticmethod
    def _is_range_overlapping(
        start: int, end: int, occupied_ranges: list[tuple[int, int]]
    ) -> bool:
        for occ_start, occ_end in occupied_ranges:
            if start < occ_end and end > occ_start:
                return True
        return False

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
        table: TableOccurrence,
        output_language: str,
    ) -> TableContext:
        document_title = self._document_title(source_path, blocks)
        section_title = (
            self._nearest_heading(blocks, table.block_order) or document_title
        )
        caption_text = self._caption_text(blocks, table.block_order)
        before_text = self._neighbor_text(blocks, table.block_order, direction=-1)
        after_text = self._neighbor_text(blocks, table.block_order, direction=1)
        reference_text = self._reference_text(
            blocks=blocks,
            table=table,
            caption_text=caption_text,
            before_text=before_text,
            after_text=after_text,
        )
        return TableContext(
            document_title=document_title,
            section_title=section_title,
            caption_text=caption_text,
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
            if block.block_type != "text":
                idx += direction
                continue

            cleaned = self._clean_block_text(block.text)
            if cleaned and not self._looks_like_table_block(cleaned):
                return self._truncate(cleaned, self.context_char_limit)
            idx += direction
        return ""

    def _caption_text(self, blocks: list[MarkdownBlock], block_order: int) -> str:
        for offset in (-1, 1):
            idx = block_order + offset
            if not (0 <= idx < len(blocks)):
                continue
            block = blocks[idx]
            if block.block_type != "text":
                continue
            cleaned = self._clean_block_text(block.text)
            if cleaned and _TABLE_CAPTION_RE.match(cleaned):
                return self._truncate(cleaned, self.context_char_limit)
        return ""

    def _reference_text(
        self,
        blocks: list[MarkdownBlock],
        table: TableOccurrence,
        caption_text: str,
        before_text: str,
        after_text: str,
    ) -> str:
        best_score = 0
        best_text = ""
        caption_norm = self._normalize_text(caption_text)

        for block in blocks:
            if block.order == table.block_order or block.block_type != "text":
                continue

            distance = abs(block.order - table.block_order)
            if distance > 6:
                continue

            cleaned = self._clean_block_text(block.text)
            if not cleaned or self._looks_like_table_block(cleaned):
                continue

            normalized = self._normalize_text(cleaned)
            score = max(0, 8 - distance)
            if any(hint in normalized for hint in _TABLE_REFERENCE_HINTS):
                score += 5
            if caption_norm and caption_norm[:40] and caption_norm[:40] in normalized:
                score += 8
            if distance <= 1:
                score += 3

            if score > best_score:
                best_score = score
                best_text = cleaned

        if best_text:
            return self._truncate(best_text, self.context_char_limit)

        for fallback in (caption_text, before_text, after_text):
            if fallback and any(
                hint in self._normalize_text(fallback)
                for hint in _TABLE_REFERENCE_HINTS
            ):
                return self._truncate(fallback, self.context_char_limit)
        return ""

    def _parse_table(self, table: TableOccurrence) -> dict[str, Any]:
        if table.table_format == "html":
            return self._parse_html_table(table.raw_table)
        return self._parse_markdown_table(table.raw_table)

    def _parse_markdown_table(self, raw_table: str) -> dict[str, Any]:
        lines = [
            line.strip()
            for line in raw_table.replace("\r\n", "\n").split("\n")
            if line.strip()
        ]
        headers = self._split_markdown_row(lines[0]) if lines else []
        data_rows = [self._split_markdown_row(line) for line in lines[2:]]
        normalized_rows = [self._limit_cells(row) for row in data_rows[: self.max_rows]]
        preview = self._rows_to_tsv(self._limit_cells(headers), normalized_rows)

        return {
            "table_format": "markdown",
            "headers": self._limit_cells(headers),
            "row_count": len(data_rows),
            "column_count": max(
                (len(headers), *(len(row) for row in data_rows)), default=0
            ),
            "preview_rows": normalized_rows,
            "preview_text": preview[: self.max_table_chars],
        }

    def _parse_html_table(self, raw_table: str) -> dict[str, Any]:
        caption_match = _HTML_CAPTION_RE.search(raw_table)
        caption = self._html_to_text(caption_match.group(1)) if caption_match else ""

        header_row: list[str] = []
        rows: list[list[str]] = []

        for row_match in _HTML_ROW_RE.finditer(raw_table):
            row_html = row_match.group(1)
            cells: list[str] = []
            has_header_cell = False

            for cell_match in _HTML_CELL_RE.finditer(row_html):
                tag_name = cell_match.group(1).lower()
                cell_text = self._html_to_text(cell_match.group(2))
                cells.append(cell_text)
                if tag_name == "th":
                    has_header_cell = True

            if not cells:
                continue

            if not header_row and has_header_cell:
                header_row = cells
            else:
                rows.append(cells)

        if not header_row and rows:
            header_row = rows[0]
            rows = rows[1:]

        normalized_header = self._limit_cells(header_row)
        normalized_rows = [self._limit_cells(row) for row in rows[: self.max_rows]]
        preview = self._rows_to_tsv(normalized_header, normalized_rows)
        if caption:
            preview = f"Caption: {caption}\n{preview}".strip()

        return {
            "table_format": "html",
            "headers": normalized_header,
            "row_count": len(rows),
            "column_count": max(
                (len(header_row), *(len(row) for row in rows)), default=0
            ),
            "preview_rows": normalized_rows,
            "preview_text": preview[: self.max_table_chars],
            "caption": caption,
        }

    def _enhance_single_table(
        self,
        table: TableOccurrence,
        context: TableContext,
        parsed_table: dict[str, Any],
        cache: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        cache_key = self._cache_key(table.raw_table, context, parsed_table)
        if cache_key in cache:
            cached = dict(cache[cache_key])
            cached["occurrence_id"] = table.occurrence_id
            cached["cached"] = True
            return cached

        result: dict[str, Any] = {
            "occurrence_id": table.occurrence_id,
            "table_format": table.table_format,
            "headers": parsed_table.get("headers", []),
            "row_count": parsed_table.get("row_count", 0),
            "column_count": parsed_table.get("column_count", 0),
            "status": "failed",
            "cached": False,
            "enhancement_markdown": "",
            "error": "",
        }

        try:
            for attempt in range(3):
                try:
                    payload = self._run_table_analysis(
                        context=context, parsed_table=parsed_table
                    )
                    enhancement_markdown = self._format_enhancement_block(
                        payload=payload,
                        output_language=context.output_language,
                    )
                    result.update(
                        {
                            "status": "enhanced",
                            "enhancement_markdown": enhancement_markdown,
                        }
                    )
                    break
                except Exception:
                    if attempt == 2:
                        raise
        except Exception as exc:
            result["error"] = str(exc)

        cache[cache_key] = {
            "table_format": result["table_format"],
            "headers": result["headers"],
            "row_count": result["row_count"],
            "column_count": result["column_count"],
            "status": result["status"],
            "enhancement_markdown": result["enhancement_markdown"],
            "error": result["error"],
        }
        return result

    def _run_table_analysis(
        self,
        *,
        context: TableContext,
        parsed_table: dict[str, Any],
    ) -> dict[str, Any]:
        language_note = (
            "语言要求：本文档是中文文档。所有 JSON 字段值必须使用简体中文书写，禁止在任何字段中使用英文。"
            if context.output_language == "zh"
            else "CRITICAL LANGUAGE REQUIREMENT: This document is written in English. "
            "You MUST write ALL JSON field values in English. Do NOT use Chinese for any field."
        )
        prompt_payload = {
            "document_title": context.document_title,
            "section_title": context.section_title,
            "caption_text": context.caption_text,
            "reference_text": context.reference_text,
            "before_text": context.before_text,
            "after_text": context.after_text,
            "table_format": parsed_table.get("table_format"),
            "row_count": parsed_table.get("row_count"),
            "column_count": parsed_table.get("column_count"),
            "headers": parsed_table.get("headers", []),
            "preview_text": parsed_table.get("preview_text", ""),
        }
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你分析嵌入在 Markdown 文档中的表格。"
                        "仅返回严格的 JSON，不要使用 markdown 代码围栏。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "分析以下表格，生成面向检索的增强信息。\n\n"
                        "要求：\n"
                        "- 基于提供的表格和上下文进行分析。\n"
                        "- 保留重要的方法名、数据集名、指标名和关键数值。\n"
                        "- 不要编造缺失的值。\n"
                        "- 如果表格不清晰或格式错误，请在不确定性字段中说明。\n"
                        "- 每个字段保持简洁但信息量充足。\n"
                        f"- {language_note}\n\n"
                        "返回一个 JSON 对象，包含以下键：\n"
                        "summary: string (表格摘要)\n"
                        "key_dimensions: string[] (关键维度)\n"
                        "main_findings: string[] (主要发现)\n"
                        "notable_values: string[] (关键数值)\n"
                        "retrieval_text: string (检索文本)\n"
                        "uncertainty: string (不确定性)\n\n"
                        f"输入 JSON:\n{json.dumps(prompt_payload, ensure_ascii=False)}"
                    ),
                },
            ],
            "max_tokens": self.text_limit,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=(15, 180),
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = self._parse_json_object(content)
        if parsed is None:
            raise ValueError("model returned non-JSON response")
        return parsed

    def _format_enhancement_block(
        self,
        *,
        payload: dict[str, Any],
        output_language: str,
    ) -> str:
        summary = str(payload.get("summary") or "").strip()
        retrieval_text = str(payload.get("retrieval_text") or "").strip()
        key_dimensions = self._normalize_string_list(payload.get("key_dimensions"))
        main_findings = self._normalize_string_list(payload.get("main_findings"))
        notable_values = self._normalize_string_list(payload.get("notable_values"))
        uncertainty = str(payload.get("uncertainty") or "").strip()

        if not any(
            [
                summary,
                retrieval_text,
                key_dimensions,
                main_findings,
                notable_values,
                uncertainty,
            ]
        ):
            raise ValueError("empty table enhancement response")

        if output_language == "zh":
            summary_label = "表格摘要："
            dimensions_label = "关键维度："
            findings_label = "主要发现："
            values_label = "关键数值："
            retrieval_label = "检索摘要："
            uncertainty_label = "不确定性："
        else:
            summary_label = "Table Summary:"
            dimensions_label = "Key Dimensions:"
            findings_label = "Main Findings:"
            values_label = "Notable Values:"
            retrieval_label = "Retrieval Text:"
            uncertainty_label = "Uncertainty:"

        parts = ["<!-- table-enhance:start -->"]
        if summary:
            parts.append(f"{summary_label} {summary}")
        if key_dimensions:
            parts.append(dimensions_label)
            parts.extend(f"- {item}" for item in key_dimensions)
        if main_findings:
            parts.append(findings_label)
            parts.extend(f"- {item}" for item in main_findings)
        if notable_values:
            parts.append(values_label)
            parts.extend(f"- {item}" for item in notable_values)
        if retrieval_text:
            parts.append(retrieval_label)
            parts.append(retrieval_text)
        if uncertainty:
            parts.append(f"{uncertainty_label} {uncertainty}")
        parts.append("<!-- table-enhance:end -->")
        return "\n".join(parts)

    def _render_enhanced_markdown(
        self,
        *,
        text: str,
        tables: list[TableOccurrence],
        results: list[dict[str, Any]],
        newline: str,
    ) -> str:
        result_map = {item["occurrence_id"]: item for item in results}
        chunks: list[str] = []
        cursor = 0

        for table in tables:
            chunks.append(text[cursor : table.end])
            info = result_map.get(table.occurrence_id, {})
            if info.get("status") == "enhanced" and info.get("enhancement_markdown"):
                inserted = str(info["enhancement_markdown"])
            else:
                error = str(info.get("error") or "unknown error").strip()
                inserted = (
                    "<!-- table-enhance:start -->\n"
                    f"表格增强失败: {error}\n"
                    "<!-- table-enhance:end -->"
                )

            chunks.append(f"{newline}{newline}{inserted}")
            cursor = table.end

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
            f"{source_path.stem}.table_enhanced{source_path.suffix}"
        )

    @staticmethod
    def _extract_heading_text(text: str) -> str:
        match = _HEADING_RE.match(text)
        return match.group(2).strip() if match else ""

    @staticmethod
    def _clean_block_text(text: str) -> str:
        lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
        return " ".join(line for line in lines if line).strip()

    @staticmethod
    def _normalize_text(text: str) -> str:
        return " ".join((text or "").strip().lower().split())

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    @staticmethod
    def _split_markdown_row(line: str) -> list[str]:
        stripped = line.strip().strip("|")
        return [cell.strip() for cell in stripped.split("|")]

    def _limit_cells(self, row: list[str]) -> list[str]:
        return [self._truncate(cell, 120) for cell in row[: self.max_cols]]

    @staticmethod
    def _rows_to_tsv(headers: list[str], rows: list[list[str]]) -> str:
        parts: list[str] = []
        if headers:
            parts.append("\t".join(headers))
        for row in rows:
            parts.append("\t".join(row))
        return "\n".join(parts)

    @staticmethod
    def _html_to_text(value: str) -> str:
        text = _HTML_TAG_RE.sub(" ", value)
        return " ".join(html.unescape(text).split())

    @staticmethod
    def _looks_like_table_block(text: str) -> bool:
        compact = text.strip()
        return "<table" in compact.lower() or (
            "|" in compact and compact.count("|") >= 2
        )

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

    @staticmethod
    def _cache_key(
        raw_table: str,
        context: TableContext,
        parsed_table: dict[str, Any],
    ) -> str:
        payload = {
            "raw_table": raw_table,
            "caption_text": context.caption_text,
            "reference_text": context.reference_text,
            "before_text": context.before_text,
            "after_text": context.after_text,
            "preview_text": parsed_table.get("preview_text", ""),
            "output_language": context.output_language,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def _normalize_string_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        result: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if text:
                result.append(text)
        return result

    @staticmethod
    def _parse_json_object(text: str) -> dict[str, Any] | None:
        raw = (text or "").strip()
        if not raw:
            return None

        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

        cleaned = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).strip("` \n")
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
        return None


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="增强 Markdown 中的表格说明，生成带表格增强说明的新 Markdown 文件。",
    )
    parser.add_argument(
        "md_path",
        help="待增强的 Markdown 文件路径，例如 backend/app/.../data/{task_id}/full.md",
    )
    parser.add_argument(
        "--output-path",
        dest="output_path",
        default=None,
        help="增强后 Markdown 的输出路径。默认生成同目录下的 *.table_enhanced.md",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="直接覆盖原始 Markdown 文件。",
    )
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="保留已有表格增强块，不先清理旧结果。",
    )
    parser.add_argument(
        "--text-limit",
        type=int,
        default=1200,
        help="单张表格调用大模型时允许返回的最大 token 数。",
    )
    parser.add_argument(
        "--context-char-limit",
        type=int,
        default=800,
        help="提取给大模型的表格前后文最大字符数。",
    )
    parser.add_argument(
        "--max-table-chars",
        type=int,
        default=5000,
        help="传给大模型的表格预览文本最大字符数。",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=12,
        help="传给大模型的表格预览最大行数。",
    )
    parser.add_argument(
        "--max-cols",
        type=int,
        default=8,
        help="传给大模型的表格预览最大列数。",
    )
    parser.add_argument(
        "--max-tables",
        type=int,
        default=None,
        help="本次最多处理的表格数量，默认处理全部表格。",
    )
    parser.add_argument(
        "--model",
        default="gpt-4-turbo",
        help="用于表格增强分析的大模型名称。",
    )
    return parser


def main() -> None:
    args = _build_arg_parser().parse_args()

    service = MarkdownTableEnhanceService(
        text_limit=args.text_limit,
        context_char_limit=args.context_char_limit,
        max_tables_per_run=args.max_tables,
        max_table_chars=args.max_table_chars,
        max_rows=args.max_rows,
        max_cols=args.max_cols,
        model=args.model,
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

# python backend/app/multi_source_data_handler/services/enhance/md_table_enhance_service.py "backend/app/multi_source_data_handler/data/be9d66f7-ddf2-40b3-9530-b7bfc528617d/full.md"
