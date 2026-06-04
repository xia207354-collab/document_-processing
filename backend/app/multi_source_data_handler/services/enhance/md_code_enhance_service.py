from __future__ import annotations

import argparse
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
    r"\n*<!-- code-enhance:start -->[\s\S]*?<!-- code-enhance:end -->\n*",
    re.IGNORECASE,
)
_HTML_PRE_RE = re.compile(r"<pre\b[\s\S]*?</pre>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CODE_CAPTION_RE = re.compile(
    r"^\s*(?:algorithm|procedure|listing|code|script|command|pseudo(?:code)?|算法|伪代码|代码|命令)\s*[\dA-Za-z\-.]*\s*[:：.\-]?\s*.+$",
    re.IGNORECASE,
)
_PSEUDOCODE_LEAD_RE = re.compile(
    r"^\s*(?:input|output|initialize|repeat|until|require|ensure|step\s+\d+|for each|while|return|输入|输出|初始化|重复|直到|步骤)\b",
    re.IGNORECASE,
)
_PROGRAM_KEYWORDS = {
    "def",
    "class",
    "return",
    "import",
    "from",
    "while",
    "for",
    "if",
    "else",
    "elif",
    "try",
    "except",
    "with",
    "public",
    "private",
    "function",
    "const",
    "let",
    "var",
    "await",
    "async",
}
_PSEUDOCODE_KEYWORDS = {
    "input",
    "output",
    "initialize",
    "repeat",
    "until",
    "procedure",
    "algorithm",
    "require",
    "ensure",
    "foreach",
    "for each",
}
_SHELL_HINTS = ("python ", "bash ", "pip ", "conda ", "npm ", "curl ", "wget ", "--", "$ ")
_CONFIG_HINTS = (":", "{", "}", "[", "]", "true", "false", "null", "=")
_REFERENCE_HINTS = (
    "algorithm",
    "procedure",
    "listing",
    "code",
    "script",
    "command",
    "pseudo",
    "snippet",
    "算法",
    "伪代码",
    "代码",
    "命令",
    "脚本",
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
class CodeOccurrence:
    occurrence_id: str
    raw_code: str
    code_body: str
    code_format: str
    language_hint: str
    start: int
    end: int
    block_order: int
    confidence: float
    caption_text: str = ""


@dataclass(slots=True)
class CodeContext:
    document_title: str
    section_title: str
    caption_text: str
    before_text: str
    after_text: str
    reference_text: str
    output_language: str


class MarkdownCodeEnhanceService:
    def __init__(
        self,
        text_limit: int = 1200,
        context_char_limit: int = 800,
        max_code_chars: int = 5000,
        candidate_score_threshold: float = 6.0,
        max_code_blocks_per_run: int | None = None,
        model: str = "gpt-4-turbo",
    ) -> None:
        self.text_limit = max(400, text_limit)
        self.context_char_limit = max(200, context_char_limit)
        self.max_code_chars = max(800, max_code_chars)
        self.candidate_score_threshold = candidate_score_threshold
        self.max_code_blocks_per_run = max_code_blocks_per_run
        self.model = model
        self.api_key = settings.OPENAI_KEY
        self.base_url = settings.OPENAI_BASE_URL.rstrip("/")
        self._candidate_classifier_enabled = True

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
        occurrences = self._extract_code_occurrences(working_text, blocks)
        if self.max_code_blocks_per_run is not None:
            occurrences = occurrences[: self.max_code_blocks_per_run]

        cache: dict[str, dict[str, Any]] = {}
        results: list[dict[str, Any]] = []
        for occurrence in occurrences:
            context = self._collect_context(
                source_path=source_path,
                blocks=blocks,
                occurrence=occurrence,
                output_language=output_language,
            )
            result = self._enhance_single_occurrence(
                occurrence=occurrence,
                context=context,
                cache=cache,
            )
            results.append(result)

        enhanced_text = self._render_enhanced_markdown(
            text=working_text,
            occurrences=occurrences,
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
            "total_code_blocks": len(occurrences),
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

    def _make_block(self, chunk: str, start: int, end: int, order: int) -> MarkdownBlock:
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

    def _extract_code_occurrences(self, text: str, blocks: list[MarkdownBlock]) -> list[CodeOccurrence]:
        explicit = self._extract_explicit_code_blocks(text, blocks)
        occupied = [(item.start, item.end) for item in explicit]
        candidates = self._extract_candidate_code_blocks(text, blocks, occupied)
        merged = explicit + candidates
        merged.sort(key=lambda item: (item.start, item.end))
        for idx, item in enumerate(merged, start=1):
            item.occurrence_id = f"code-{idx}"
        return merged

    def _extract_explicit_code_blocks(self, text: str, blocks: list[MarkdownBlock]) -> list[CodeOccurrence]:
        occurrences: list[CodeOccurrence] = []
        for item in self._scan_fenced_blocks(text):
            body = item["body"].strip("\n")
            if not body.strip():
                continue
            start = int(item["start"])
            end = int(item["end"])
            occurrences.append(
                CodeOccurrence(
                    occurrence_id="",
                    raw_code=str(item["raw"]),
                    code_body=body[: self.max_code_chars],
                    code_format="fenced",
                    language_hint=str(item["lang"]).strip(),
                    start=start,
                    end=end,
                    block_order=self._block_order_for_offset(blocks, start),
                    confidence=1.0,
                )
            )

        for match in _HTML_PRE_RE.finditer(text):
            raw = match.group(0)
            body = self._strip_html_code(raw).strip()
            if not body:
                continue
            start, end = match.span()
            occurrences.append(
                CodeOccurrence(
                    occurrence_id="",
                    raw_code=raw,
                    code_body=body[: self.max_code_chars],
                    code_format="html-pre",
                    language_hint="",
                    start=start,
                    end=end,
                    block_order=self._block_order_for_offset(blocks, start),
                    confidence=1.0,
                )
            )
        return self._dedupe_overlaps(occurrences)

    @staticmethod
    def _scan_fenced_blocks(text: str) -> list[dict[str, Any]]:
        lines = text.splitlines(keepends=True)
        if not lines:
            return []

        line_offsets: list[int] = []
        cursor = 0
        for line in lines:
            line_offsets.append(cursor)
            cursor += len(line)

        results: list[dict[str, Any]] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.lstrip()
            fence_match = re.match(r"(?P<fence>`{3,}|~{3,})(?P<lang>[^\n`]*)\s*$", stripped)
            if not fence_match:
                i += 1
                continue

            fence = fence_match.group("fence")
            lang = fence_match.group("lang").strip()
            start_idx = i
            j = i + 1
            while j < len(lines):
                closing = lines[j].lstrip().strip()
                if closing.startswith(fence):
                    break
                j += 1
            if j >= len(lines):
                i += 1
                continue

            start = line_offsets[start_idx]
            end = line_offsets[j] + len(lines[j])
            body = "".join(lines[start_idx + 1 : j])
            results.append(
                {
                    "raw": text[start:end],
                    "body": body,
                    "lang": lang,
                    "start": start,
                    "end": end,
                }
            )
            i = j + 1
        return results

    def _extract_candidate_code_blocks(
        self,
        text: str,
        blocks: list[MarkdownBlock],
        occupied: list[tuple[int, int]],
    ) -> list[CodeOccurrence]:
        occurrences: list[CodeOccurrence] = []
        for idx, block in enumerate(blocks):
            if block.block_type != "text":
                continue
            if self._overlaps_any(block.start, block.end, occupied):
                continue

            raw = block.text.strip()
            if not raw or len(raw) < 20:
                continue

            score = self._score_code_candidate(raw)
            caption_text = ""
            start = block.start
            end = block.end
            code_body = raw
            code_format = "candidate"

            if idx > 0:
                prev_block = blocks[idx - 1]
                prev_text = self._clean_block_text(prev_block.text)
                if prev_block.block_type == "text" and prev_text and _CODE_CAPTION_RE.match(prev_text):
                    score += 3
                    caption_text = prev_text
                    start = prev_block.start
                    code_body = f"{prev_text}\n{raw}"
                    code_format = "captioned-candidate"

            if score < self.candidate_score_threshold:
                continue

            if self._candidate_classifier_enabled:
                try:
                    classification = self._classify_code_candidate(raw, caption_text)
                except Exception:
                    self._candidate_classifier_enabled = False
                    classification = self._fallback_candidate_classification(raw, caption_text, score)
            else:
                classification = self._fallback_candidate_classification(raw, caption_text, score)
            if not classification.get("is_code_like", False):
                continue

            confidence = float(classification.get("confidence") or 0)
            if confidence < 0.45:
                continue

            occurrences.append(
                CodeOccurrence(
                    occurrence_id="",
                    raw_code=text[start:end],
                    code_body=code_body[: self.max_code_chars],
                    code_format=code_format,
                    language_hint=str(classification.get("code_kind") or "").strip(),
                    start=start,
                    end=end,
                    block_order=self._block_order_for_offset(blocks, start),
                    confidence=confidence,
                    caption_text=caption_text,
                )
            )
        return self._dedupe_overlaps(occurrences)

    def _classify_code_candidate(self, raw_text: str, caption_text: str) -> dict[str, Any]:
        payload = {
            "caption_text": caption_text,
            "candidate_text": raw_text[:2000],
        }
        request_payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你对 Markdown 文本块进行分类。"
                        "仅返回严格的 JSON，键为："
                        "is_code_like, code_kind, confidence, reason。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "判断候选文本块是否应作为代码类块进行 Markdown 增强。\n"
                        "有效的 code_kind 值：program_code（程序代码）, pseudo_code（伪代码）, shell_command（Shell命令）, config_block（配置块）, api_usage（API用法）, unknown（未知）。\n"
                        "对于真实代码、Shell 命令、配置片段或算法伪代码，使用 is_code_like=true。\n"
                        "对于普通文本、表格、公式或引用，使用 is_code_like=false。\n"
                        f"输入 JSON:\n{json.dumps(payload, ensure_ascii=False)}"
                    ),
                },
            ],
            "max_tokens": 300,
        }
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers=self._auth_headers(),
            json=request_payload,
            timeout=(5, 30),
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = self._parse_json_object(content) or {}
        return {
            "is_code_like": bool(parsed.get("is_code_like", False)),
            "code_kind": str(parsed.get("code_kind") or "unknown"),
            "confidence": parsed.get("confidence", 0),
            "reason": str(parsed.get("reason") or ""),
        }

    def _fallback_candidate_classification(
        self,
        raw_text: str,
        caption_text: str,
        score: float,
    ) -> dict[str, Any]:
        lowered = raw_text.lower()
        caption_lower = caption_text.lower()
        code_kind = "unknown"
        if any(hint in lowered for hint in _SHELL_HINTS):
            code_kind = "shell_command"
        elif any(token in lowered for token in _PROGRAM_KEYWORDS):
            code_kind = "program_code"
        elif any(token in lowered for token in _PSEUDOCODE_KEYWORDS) or _PSEUDOCODE_LEAD_RE.search(raw_text):
            code_kind = "pseudo_code"
        elif any(hint in lowered for hint in ("{", "}", "true", "false", "null")):
            code_kind = "config_block"
        elif "api" in lowered or "sdk" in lowered:
            code_kind = "api_usage"

        caption_boost = 1.0 if (_CODE_CAPTION_RE.match(caption_text) or any(hint in caption_lower for hint in _REFERENCE_HINTS)) else 0.0
        confidence = min(0.95, 0.35 + (score / 12.0) + caption_boost * 0.1)
        is_code_like = score >= self.candidate_score_threshold + 1.0 or code_kind != "unknown"
        return {
            "is_code_like": is_code_like,
            "code_kind": code_kind,
            "confidence": confidence,
            "reason": "heuristic fallback",
        }

    def _collect_context(
        self,
        *,
        source_path: Path,
        blocks: list[MarkdownBlock],
        occurrence: CodeOccurrence,
        output_language: str,
    ) -> CodeContext:
        document_title = self._document_title(source_path, blocks)
        section_title = self._nearest_heading(blocks, occurrence.block_order) or document_title
        before_text = self._neighbor_text(blocks, occurrence.block_order, direction=-1)
        after_text = self._neighbor_text(blocks, occurrence.block_order, direction=1)
        caption_text = occurrence.caption_text or self._caption_text(blocks, occurrence.block_order)
        reference_text = self._reference_text(
            blocks=blocks,
            occurrence=occurrence,
            caption_text=caption_text,
            before_text=before_text,
            after_text=after_text,
        )
        return CodeContext(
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

    def _neighbor_text(self, blocks: list[MarkdownBlock], block_order: int, direction: int) -> str:
        idx = block_order + direction
        while 0 <= idx < len(blocks):
            block = blocks[idx]
            if block.block_type == "text":
                cleaned = self._clean_block_text(block.text)
                if cleaned and not self._looks_like_code_block(cleaned):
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
            if cleaned and _CODE_CAPTION_RE.match(cleaned):
                return self._truncate(cleaned, self.context_char_limit)
        return ""

    def _reference_text(
        self,
        *,
        blocks: list[MarkdownBlock],
        occurrence: CodeOccurrence,
        caption_text: str,
        before_text: str,
        after_text: str,
    ) -> str:
        best_score = 0
        best_text = ""
        anchor_terms = {
            token
            for token in re.split(
                r"[^a-z0-9_\u4e00-\u9fff]+",
                self._normalize_text(caption_text or occurrence.language_hint),
            )
            if len(token) >= 2
        }
        for block in blocks:
            if block.order == occurrence.block_order or block.block_type != "text":
                continue
            distance = abs(block.order - occurrence.block_order)
            if distance > 6:
                continue
            cleaned = self._clean_block_text(block.text)
            if not cleaned or self._looks_like_code_block(cleaned):
                continue
            normalized = self._normalize_text(cleaned)
            score = max(0, 8 - distance)
            if _CODE_CAPTION_RE.match(cleaned):
                score += 4
            if any(term in normalized for term in anchor_terms):
                score += 5
            if any(hint in normalized for hint in _REFERENCE_HINTS):
                score += 3
            if distance <= 1:
                score += 2
            if score > best_score:
                best_score = score
                best_text = cleaned
        if best_text:
            return self._truncate(best_text, self.context_char_limit)
        for fallback in (caption_text, before_text, after_text):
            if fallback:
                return self._truncate(fallback, self.context_char_limit)
        return ""

    def _enhance_single_occurrence(
        self,
        *,
        occurrence: CodeOccurrence,
        context: CodeContext,
        cache: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        cache_key = self._cache_key(occurrence, context)
        if cache_key in cache:
            cached = dict(cache[cache_key])
            cached["occurrence_id"] = occurrence.occurrence_id
            cached["cached"] = True
            return cached

        result: dict[str, Any] = {
            "occurrence_id": occurrence.occurrence_id,
            "code_format": occurrence.code_format,
            "language_hint": occurrence.language_hint,
            "confidence": occurrence.confidence,
            "status": "failed",
            "cached": False,
            "enhancement_markdown": "",
            "error": "",
        }
        try:
            for attempt in range(3):
                try:
                    payload = self._run_code_analysis(occurrence=occurrence, context=context)
                    result["enhancement_markdown"] = self._format_enhancement_block(
                        payload=payload,
                        output_language=context.output_language,
                    )
                    result["status"] = "enhanced"
                    break
                except Exception:
                    if attempt == 2:
                        raise
        except Exception as exc:
            result["error"] = str(exc)

        cache[cache_key] = {
            "code_format": result["code_format"],
            "language_hint": result["language_hint"],
            "confidence": result["confidence"],
            "status": result["status"],
            "enhancement_markdown": result["enhancement_markdown"],
            "error": result["error"],
        }
        return result

    def _run_code_analysis(
        self,
        *,
        occurrence: CodeOccurrence,
        context: CodeContext,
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
            "code_format": occurrence.code_format,
            "language_hint": occurrence.language_hint,
            "confidence": occurrence.confidence,
            "code_text": occurrence.code_body[: self.max_code_chars],
        }
        request_payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你分析嵌入在 Markdown 文档中的代码块。"
                        "仅返回严格的 JSON，不要使用 markdown 代码围栏。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "分析以下代码类块，生成面向检索的增强信息。\n\n"
                        "要求：\n"
                        "- 基于提供的代码和上下文进行分析。\n"
                        "- 保留重要的变量名、函数名、CLI 标志、配置键或算法术语。\n"
                        "- 不要假设代码是可执行或完整的。\n"
                        "- 如果代码块是伪代码，请解释算法步骤而非编程语法细节。\n"
                        "- 每个字段保持简洁。\n"
                        f"- {language_note}\n\n"
                        "返回一个 JSON 对象，包含以下键：\n"
                        "summary: string (摘要)\n"
                        "code_type: string (代码类型)\n"
                        "inputs: string[] (输入)\n"
                        "outputs: string[] (输出)\n"
                        "key_steps: string[] (关键步骤)\n"
                        "symbols: string[] (关键符号)\n"
                        "retrieval_text: string (检索文本)\n"
                        "uncertainty: string (不确定性)\n\n"
                        f"输入 JSON:\n{json.dumps(prompt_payload, ensure_ascii=False)}"
                    ),
                },
            ],
            "max_tokens": self.text_limit,
        }
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers=self._auth_headers(),
            json=request_payload,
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
        code_type = str(payload.get("code_type") or "").strip()
        retrieval_text = str(payload.get("retrieval_text") or "").strip()
        uncertainty = str(payload.get("uncertainty") or "").strip()
        inputs = self._normalize_string_list(payload.get("inputs"))
        outputs = self._normalize_string_list(payload.get("outputs"))
        key_steps = self._normalize_string_list(payload.get("key_steps"))
        symbols = self._normalize_string_list(payload.get("symbols"))
        if not any([summary, code_type, retrieval_text, uncertainty, inputs, outputs, key_steps, symbols]):
            raise ValueError("empty code enhancement response")

        if output_language == "zh":
            summary_label = "代码摘要："
            type_label = "代码类型："
            inputs_label = "输入："
            outputs_label = "输出："
            steps_label = "关键步骤："
            symbols_label = "关键符号："
            retrieval_label = "检索摘要："
            uncertainty_label = "不确定性："
        else:
            summary_label = "Code Summary:"
            type_label = "Code Type:"
            inputs_label = "Inputs:"
            outputs_label = "Outputs:"
            steps_label = "Key Steps:"
            symbols_label = "Symbols:"
            retrieval_label = "Retrieval Text:"
            uncertainty_label = "Uncertainty:"

        parts = ["<!-- code-enhance:start -->"]
        if summary:
            parts.append(f"{summary_label} {summary}")
        if code_type:
            parts.append(f"{type_label} {code_type}")
        if inputs:
            parts.append(inputs_label)
            parts.extend(f"- {item}" for item in inputs)
        if outputs:
            parts.append(outputs_label)
            parts.extend(f"- {item}" for item in outputs)
        if key_steps:
            parts.append(steps_label)
            parts.extend(f"- {item}" for item in key_steps)
        if symbols:
            parts.append(symbols_label)
            parts.extend(f"- {item}" for item in symbols)
        if retrieval_text:
            parts.append(retrieval_label)
            parts.append(retrieval_text)
        if uncertainty:
            parts.append(f"{uncertainty_label} {uncertainty}")
        parts.append("<!-- code-enhance:end -->")
        return "\n".join(parts)

    def _render_enhanced_markdown(
        self,
        *,
        text: str,
        occurrences: list[CodeOccurrence],
        results: list[dict[str, Any]],
        newline: str,
    ) -> str:
        result_map = {item["occurrence_id"]: item for item in results}
        chunks: list[str] = []
        cursor = 0
        for occurrence in occurrences:
            chunks.append(text[cursor : occurrence.end])
            info = result_map.get(occurrence.occurrence_id, {})
            if info.get("status") == "enhanced" and info.get("enhancement_markdown"):
                inserted = str(info["enhancement_markdown"])
            else:
                error = str(info.get("error") or "unknown error").strip()
                inserted = (
                    "<!-- code-enhance:start -->\n"
                    f"代码增强失败: {error}\n"
                    "<!-- code-enhance:end -->"
                )
            chunks.append(f"{newline}{newline}{inserted}")
            cursor = occurrence.end
        chunks.append(text[cursor:])
        return "".join(chunks)

    @staticmethod
    def _resolve_output_path(source_path: Path, output_path: str | None, in_place: bool) -> Path:
        if in_place:
            return source_path
        if output_path:
            return Path(output_path).expanduser().resolve()
        return source_path.with_name(f"{source_path.stem}.code_enhanced{source_path.suffix}")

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
    def _block_order_for_offset(blocks: list[MarkdownBlock], offset: int) -> int:
        for block in blocks:
            if block.start <= offset <= block.end:
                return block.order
        return -1

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    @staticmethod
    def _strip_html_code(raw_html: str) -> str:
        return " ".join(_HTML_TAG_RE.sub(" ", raw_html).split())

    @staticmethod
    def _overlaps_any(start: int, end: int, ranges: list[tuple[int, int]]) -> bool:
        for left, right in ranges:
            if start < right and end > left:
                return True
        return False

    @staticmethod
    def _dedupe_overlaps(items: list[CodeOccurrence]) -> list[CodeOccurrence]:
        if not items:
            return []
        items = sorted(
            items,
            key=lambda item: (item.start, -(item.end - item.start), -item.confidence),
        )
        result: list[CodeOccurrence] = []
        for item in items:
            if result and item.start < result[-1].end:
                prev = result[-1]
                prev_len = prev.end - prev.start
                item_len = item.end - item.start
                if item.confidence > prev.confidence or item_len > prev_len:
                    result[-1] = item
                continue
            result.append(item)
        return result

    def _score_code_candidate(self, raw: str) -> float:
        lines = [line.rstrip() for line in raw.replace("\r\n", "\n").split("\n") if line.strip()]
        if not lines:
            return 0.0
        joined = "\n".join(lines)
        lowered = joined.lower()
        score = 0.0
        if len(lines) >= 3:
            score += 1.5
        if any(_PSEUDOCODE_LEAD_RE.match(line) for line in lines[: min(4, len(lines))]):
            score += 2.5
        if any(token in lowered for token in _PROGRAM_KEYWORDS):
            score += 2.0
        if any(token in lowered for token in _PSEUDOCODE_KEYWORDS):
            score += 2.0
        if any(hint in lowered for hint in _SHELL_HINTS):
            score += 2.0
        if sum(ch in joined for ch in "{}[]();=<>") >= 3:
            score += 1.5
        if joined.count(":") >= 2 and any(hint in lowered for hint in _CONFIG_HINTS):
            score += 1.5
        if self._looks_like_indented_logic(lines):
            score += 1.5
        if self._looks_like_numbered_steps(lines):
            score += 1.0
        sentence_like = sum(1 for line in lines if line.endswith(".") and len(line.split()) > 8)
        if sentence_like >= len(lines) * 0.6:
            score -= 2.0
        return score

    @staticmethod
    def _looks_like_indented_logic(lines: list[str]) -> bool:
        indented = sum(1 for line in lines if line.startswith(("    ", "\t")))
        return indented >= 2

    @staticmethod
    def _looks_like_numbered_steps(lines: list[str]) -> bool:
        pattern = re.compile(r"^\s*(?:\d+[.)]|step\s+\d+|步骤\s*\d+)", re.IGNORECASE)
        return sum(1 for line in lines if pattern.match(line)) >= 2

    @staticmethod
    def _looks_like_code_block(text: str) -> bool:
        stripped = text.strip()
        if not stripped:
            return False
        if stripped.startswith(("```", "~~~", "<pre")):
            return True
        symbol_count = sum(stripped.count(ch) for ch in "{}[]();=<>")
        return symbol_count >= 4 and len(stripped.splitlines()) >= 2

    @staticmethod
    def _cache_key(occurrence: CodeOccurrence, context: CodeContext) -> str:
        payload = {
            "code_body": occurrence.code_body,
            "language_hint": occurrence.language_hint,
            "caption_text": context.caption_text,
            "reference_text": context.reference_text,
            "before_text": context.before_text,
            "after_text": context.after_text,
            "output_language": context.output_language,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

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

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="增强 Markdown 中的代码、命令或伪代码说明，生成带代码增强说明的新 Markdown 文件。",
    )
    parser.add_argument(
        "md_path",
        help="待增强的 Markdown 文件路径，例如 backend/app/.../data/{task_id}/full.md",
    )
    parser.add_argument(
        "--output-path",
        dest="output_path",
        default=None,
        help="增强后 Markdown 的输出路径。默认生成同目录下的 *.code_enhanced.md",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="直接覆盖原始 Markdown 文件。",
    )
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="保留已有代码增强块，不先清理旧结果。",
    )
    parser.add_argument(
        "--text-limit",
        type=int,
        default=1200,
        help="单个代码块调用大模型时允许返回的最大 token 数。",
    )
    parser.add_argument(
        "--context-char-limit",
        type=int,
        default=800,
        help="提取给大模型的代码块前后文最大字符数。",
    )
    parser.add_argument(
        "--max-code-chars",
        type=int,
        default=5000,
        help="传给大模型的代码文本最大字符数。",
    )
    parser.add_argument(
        "--candidate-score-threshold",
        type=float,
        default=6.0,
        help="候选代码块的启发式分数阈值。阈值越高，越保守。",
    )
    parser.add_argument(
        "--max-code-blocks",
        type=int,
        default=None,
        help="本次最多处理的代码块数量，默认处理全部识别结果。",
    )
    parser.add_argument(
        "--model",
        default="gpt-4-turbo",
        help="用于代码增强分析的大模型名称。",
    )
    return parser


def main() -> None:
    args = _build_arg_parser().parse_args()

    service = MarkdownCodeEnhanceService(
        text_limit=args.text_limit,
        context_char_limit=args.context_char_limit,
        max_code_chars=args.max_code_chars,
        candidate_score_threshold=args.candidate_score_threshold,
        max_code_blocks_per_run=args.max_code_blocks,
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


__all__ = ["MarkdownCodeEnhanceService"]
