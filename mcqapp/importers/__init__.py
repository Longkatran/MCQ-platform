"""Biến file sách thành danh sách câu hỏi."""
from __future__ import annotations

import json

from ..models import Option, ParsedQuestion, ParseResult
from .merge import dedupe, merge_answers
from .readers import SUPPORTED_EXTENSIONS, ocr_available, pdf_page_count, pdf_text_ratio, read_pages
from .quality import Quality, assess
from .rule_parser import DEFAULT_OPTIONS, ParseOptions, parse_pages

# Các cách tách câu thử thêm khi cách mặc định cho kết quả kém. Mỗi cách tương ứng một lỗi đã gặp thật.
ALTERNATIVES = [
    ParseOptions("keep page headers", strip_running=False),  # dòng "lặp ở đầu trang" thật ra là nội dung
    ParseOptions("strict answer key", key_jump=0),  # sách có câu hỏi mới chen ngay sau bảng đáp án
    ParseOptions("separate title lines", title_after_chapter=False),
]
SCORE_SLACK = 20  # cách khác chỉ được chọn khi điểm không kém cách mặc định quá mức này (câu thật chưa có đáp án cũng làm giảm điểm)

__all__ = ["SUPPORTED_EXTENSIONS", "ocr_available", "pdf_page_count", "parse_with_rules", "parse_with_ai", "parse_json", "pdf_text_ratio", "read_pages"]


def parse_with_rules(filename: str, data: bytes, page_range=None, ocr_lang: str | None = "eng+vie",
                     on_progress=None) -> ParseResult:
    pages = read_pages(filename, data, page_range=page_range, ocr_lang=ocr_lang, on_progress=on_progress)
    result, quality = best_parse(filename, data, pages)
    from .verify import apply_answer_checks

    apply_answer_checks(result, pages)
    result.quality = quality
    if result.n_needs_review:
        result.warnings.append(
            f"{result.n_needs_review} questions have an uncertain answer (OCR) — check the original image and confirm "
            "them in the Question bank. They are left out of practice until then."
        )
    if filename.lower().endswith(".pdf") and pdf_text_ratio(pages) < 0.5:
        if ocr_lang and not ocr_available():
            result.warnings.insert(0, "This PDF is scanned, but Tesseract OCR is not installed. Install Tesseract or use AI mode.")
        else:
            result.warnings.insert(0, "This PDF is scanned and OCR could not read much text. Try AI mode.")
    if not result.questions:
        result.warnings.insert(0, "No questions found in a recognized format. Try AI mode.")
    return result


def _parse(pages, options: ParseOptions) -> tuple[ParseResult, Quality]:
    result = merge_answers(parse_pages(pages, options))
    return result, assess(result)


def best_parse(filename: str, data: bytes, pages) -> tuple[ParseResult, Quality]:
    """Tách câu theo mọi cách (file chỉ đọc một lần), giữ cách tìm được nhiều câu CÓ ĐÁP ÁN nhất.

    Chỉ xét tỉ lệ là chưa đủ: một cách đọc có thể bỏ sót hẳn cả loạt câu mà tỉ lệ vẫn đẹp. Cách khác chỉ thắng
    khi điểm chất lượng không kém cách mặc định quá SCORE_SLACK (tránh chọn cách "tìm được nhiều" nhưng toàn rác).
    """
    default = _parse(pages, DEFAULT_OPTIONS)
    candidates = [(o.name, o, pages) for o in ALTERNATIVES]
    if filename.lower().endswith(".epub"):  # EPUB: thử cả khi không tự đánh số danh sách
        candidates.append(("no automatic list numbers", DEFAULT_OPTIONS, read_pages(filename, data, list_numbers=False)))

    def rank(res):
        r, q = res
        return (sum(x.has_answer for x in r.questions), q.score)

    best, best_name = default, DEFAULT_OPTIONS.name
    for name, opt, pg in candidates:
        res = _parse(pg, opt)
        if res[1].score >= default[1].score - SCORE_SLACK and rank(res) > rank(best):
            best, best_name = res, name
    if best_name != DEFAULT_OPTIONS.name:
        gained = rank(best)[0] - rank(default)[0]
        best[0].warnings.insert(0, f"Read with an alternative setting (“{best_name}”): it found {gained} more "
                                   "questions with an answer than the usual way.")
    return best


def parse_with_ai(filename: str, data: bytes, model: str, on_progress=None, page_range=None,
                  client=None) -> ParseResult:
    from .ai_parser import extract_with_ai

    result = extract_with_ai(filename, data, model=model, on_progress=on_progress, page_range=page_range,
                             client=client)
    result.questions = dedupe(result.questions)
    return merge_answers(result)


def parse_json(data: bytes) -> ParseResult:
    """Nhập lại file JSON đã xuất từ ứng dụng (hoặc cùng cấu trúc)."""
    raw = json.loads(data.decode("utf-8-sig"))
    if isinstance(raw, dict) and raw.get("format") == "mcq-practice-backup":
        raise ValueError("This is a full app backup. Restore it in Question bank → Manage books → Backup & restore.")
    items = raw["questions"] if isinstance(raw, dict) else raw
    qs = []
    for it in items:
        opts = it.get("options") or it.get("choices") or []
        options = []
        for i, o in enumerate(opts):
            if isinstance(o, dict):
                options.append(Option(str(o["label"]).upper(), o["text"]))
            else:  # dạng "A. nội dung"
                s = str(o)
                label = s[0].upper() if len(s) > 2 and s[1] in ".)" else chr(65 + i)
                text = s[2:].strip() if len(s) > 2 and s[1] in ".)" else s
                options.append(Option(label, text))
        ans = it.get("answer") or []
        if isinstance(ans, str):
            ans = [ans.strip()[0].upper()] if ans.strip() else []
        num = it.get("number") or it.get("original_question_num")
        qs.append(
            ParsedQuestion(
                chapter=it.get("chapter", ""),
                topic=it.get("topic", ""),
                number=int(num) if str(num or "").isdigit() else None,
                stem=it.get("stem") or it.get("question", ""),
                options=options,
                answer=[a.upper() for a in ans],
                explanation=it.get("explanation", ""),
            )
        )
    return merge_answers(ParseResult(qs))
