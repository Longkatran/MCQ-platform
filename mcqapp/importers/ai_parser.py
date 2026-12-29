"""Trích xuất câu hỏi bằng Claude: dùng cho sách định dạng phức tạp, PDF scan, sách có hình.

Claude đọc trực tiếp từng đoạn PDF (cả chữ lẫn hình trang), trả về JSON có cấu trúc.
Cần đăng nhập/khóa API Anthropic: chạy `ant auth login` hoặc đặt biến ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import base64
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ..models import AnswerEntry, Option, ParsedQuestion, ParseResult
from .readers import read_pages

DEFAULT_MODEL = "claude-opus-5-6"
PAGES_PER_CHUNK = 8
TEXT_CHARS_PER_CHUNK = 40_000

SCHEMA = {
    "type": "object",
    "properties": {
        "chapter_at_end": {
            "type": "string",
            "description": "Tên chương/phần đang có hiệu lực ở cuối đoạn này (để đoạn sau dùng tiếp).",
        },
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "chapter": {"type": "string"},
                    "topic": {"type": "string"},
                    "number": {"type": "integer"},
                    "stem": {"type": "string"},
                    "options": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"label": {"type": "string"}, "text": {"type": "string"}},
                            "required": ["label", "text"],
                            "additionalProperties": False,
                        },
                    },
                    "answer": {"type": "array", "items": {"type": "string"}},
                    "explanation": {"type": "string"},
                    "page": {"type": "integer"},
                },
                "required": ["chapter", "topic", "number", "stem", "options", "answer", "explanation", "page"],
                "additionalProperties": False,
            },
        },
        "answer_entries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "chapter": {"type": "string"},
                    "number": {"type": "integer"},
                    "answer": {"type": "array", "items": {"type": "string"}},
                    "explanation": {"type": "string"},
                },
                "required": ["chapter", "number", "answer", "explanation"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["chapter_at_end", "questions", "answer_entries"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You are extracting multiple-choice questions from a part of a study book so a learner can practise them.
The book already contains the questions, the correct answers and (often) explanations. Copy them; do not invent or solve anything.

Rules:
- Keep the book's original language and wording exactly (Vietnamese stays Vietnamese). Fix only broken line-wraps and hyphenation.
- `questions`: every multiple-choice question that STARTS in this part. Skip a question whose beginning is in an earlier part.
  - `chapter`: the chapter/section heading the question belongs to, as printed (e.g. "Chương 2: Sinh lý hô hấp"). If no heading is visible in this part, use the chapter given as context.
  - `topic`: a short topic label (2-6 words, in the book's language) describing what the question tests, more specific than the chapter.
  - `number`: the question number as printed; 0 if unnumbered.
  - `options`: labels as printed, uppercase ("A", "B", ...), text without the label.
  - `answer`: the correct option label(s) ONLY if this part shows them (an "Đáp án/Answer" line, a marked/bold/underlined/starred option, etc.). Otherwise [].
  - `explanation`: the book's explanation for this question if it is in this part, else "".
  - `page`: the page number in this file where the question starts (1-based, counting from the first page of the file); 0 if unknown.
  - If the question depends on a figure/table you can see, describe it briefly in square brackets at the end of the stem, e.g. "[Hình: ECG có sóng P đảo ngược]".
- `answer_entries`: answers/explanations printed SEPARATELY from their questions (answer key tables, "Đáp án và lời giải" sections). One entry per question number, with the chapter that key belongs to.
- Ignore non-question content (theory text, prefaces, tables of contents, headers/footers)."""


@dataclass
class Chunk:
    label: str  # vd "trang 1–8"
    first_page: int
    pdf_bytes: bytes | None = None
    text: str | None = None


def make_chunks(filename: str, data: bytes, page_range: tuple[int, int] | None = None) -> list[Chunk]:
    if Path(filename).suffix.lower() == ".pdf":
        import pymupdf

        chunks = []
        with pymupdf.open(stream=data, filetype="pdf") as src:
            first, last = page_range or (1, src.page_count)
            n = min(src.page_count, last)
            # Chồng 1 trang giữa các đoạn để không cắt đôi câu hỏi; câu trùng sẽ được lọc bỏ sau.
            start = max(1, first) - 1
            while start < n:
                end = min(start + PAGES_PER_CHUNK, n)
                part = pymupdf.open()
                part.insert_pdf(src, from_page=start, to_page=end - 1)
                chunks.append(Chunk(f"pages {start + 1}–{end}", start + 1, pdf_bytes=part.tobytes()))
                part.close()
                if end >= n:
                    break
                start = end - 1
        return chunks
    text = "\n".join(p.text for p in read_pages(filename, data))
    chunks, buf, size = [], [], 0
    for line in text.splitlines(keepends=True):
        buf.append(line)
        size += len(line)
        if size >= TEXT_CHARS_PER_CHUNK:
            chunks.append("".join(buf))
            # giữ lại ~40 dòng cuối làm phần chồng lấn
            buf, size = buf[-40:], sum(len(x) for x in buf[-40:])
    if buf:
        chunks.append("".join(buf))
    return [Chunk(f"part {i + 1}/{len(chunks)}", 1, text=c) for i, c in enumerate(chunks)]


def _content_for(chunk: Chunk, chapter: str) -> list[dict]:
    context = (
        f"This is {chunk.label} of the book."
        + (f' The chapter in effect at the start of this part is: "{chapter}".' if chapter else "")
    )
    blocks: list[dict] = []
    if chunk.pdf_bytes is not None:
        blocks.append(
            {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": base64.standard_b64encode(chunk.pdf_bytes).decode(),
                },
            }
        )
    else:
        blocks.append({"type": "text", "text": f"<book_part>\n{chunk.text}\n</book_part>"})
    blocks.append({"type": "text", "text": context + "\n\n" + INSTRUCTIONS})
    return blocks


class AIExtractionError(RuntimeError):
    pass


def extract_chunk(client, chunk: Chunk, chapter: str, model: str = DEFAULT_MODEL) -> dict:
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": _content_for(chunk, chapter)}],
    ) as stream:
        message = stream.get_final_message()
    if message.stop_reason == "refusal":
        raise AIExtractionError(f"Claude declined to process {chunk.label}.")
    if message.stop_reason == "max_tokens":
        raise AIExtractionError(f"{chunk.label} is too long and the result was cut off. Use fewer pages per chunk.")
    text = "".join(b.text for b in message.content if b.type == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise AIExtractionError(f"Could not read the result for {chunk.label}: {e}") from e


def extract_with_ai(
    filename: str,
    data: bytes,
    model: str = DEFAULT_MODEL,
    client=None,
    on_progress: Callable[[int, int, str], None] | None = None,
    page_range: tuple[int, int] | None = None,
) -> ParseResult:
    if client is None:
        import anthropic

        client = anthropic.Anthropic()
    chunks = make_chunks(filename, data, page_range)
    result = ParseResult(questions=[], answer_entries=[], warnings=[])
    chapter = ""
    for i, chunk in enumerate(chunks):
        if on_progress:
            on_progress(i, len(chunks), chunk.label)
        try:
            out = extract_chunk(client, chunk, chapter, model)
        except AIExtractionError as e:
            result.warnings.append(str(e))
            continue
        for q in _questions_from(out, chunk):
            result.questions.append(q)
        for e in out.get("answer_entries", []):
            if e.get("answer"):
                result.answer_entries.append(
                    AnswerEntry(
                        chapter=e.get("chapter", "") or chapter,
                        number=int(e.get("number") or 0),
                        answer=[a.strip().upper() for a in e["answer"]],
                        explanation=e.get("explanation", ""),
                    )
                )
        chapter = out.get("chapter_at_end") or chapter
    if on_progress:
        on_progress(len(chunks), len(chunks), "xong")
    return result


def _questions_from(out: dict, chunk: Chunk) -> Iterator[ParsedQuestion]:
    for q in out.get("questions", []):
        options = [Option(o["label"].strip().upper().rstrip(".)"), o["text"].strip()) for o in q.get("options", [])]
        if len(options) < 2:
            continue
        page = int(q.get("page") or 0)
        yield ParsedQuestion(
            chapter=q.get("chapter", ""),
            topic=q.get("topic", ""),
            number=int(q["number"]) if q.get("number") else None,
            stem=q.get("stem", "").strip(),
            options=options,
            answer=[a.strip().upper().rstrip(".)") for a in q.get("answer", [])],
            explanation=q.get("explanation", "").strip(),
            page=(chunk.first_page + page - 1) if page else None,
        )


def estimate_cost(filename: str, data: bytes, page_range: tuple[int, int] | None = None) -> tuple[int, float]:
    """Ước tính (số đoạn, chi phí USD) với Claude Opus 5.6 ($4/$20 mỗi triệu token vào/ra)."""
    if Path(filename).suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as doc:
            n_pages = doc.page_count
        if page_range:
            n_pages = max(1, min(n_pages, page_range[1]) - max(1, page_range[0]) + 1)
        chunks = max(1, -(-n_pages // (PAGES_PER_CHUNK - 1)))
        in_tok = n_pages * 2500 * (PAGES_PER_CHUNK / (PAGES_PER_CHUNK - 1))
        out_tok = n_pages * 900
    else:
        n_chars = len(data)
        chunks = max(1, -(-n_chars // TEXT_CHARS_PER_CHUNK))
        in_tok = n_chars / 3
        out_tok = n_chars / 3.5
    return chunks, round(in_tok / 1e6 * 4 + out_tok / 1e6 * 20, 2)
