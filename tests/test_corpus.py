"""Bộ mẫu kiểm tra cho từng KIỂU SÁCH đã gặp.

Mỗi mẫu tự tạo (không chứa nội dung sách thật — repo công khai), mô phỏng đúng cách trình bày của một kiểu sách.
Sửa bộ đọc cho sách mới mà làm hỏng kiểu cũ thì test ở đây báo ngay.
Mỗi mẫu được đọc qua toàn bộ quy trình như khi người dùng tải sách lên (parse_with_rules: tách câu, thử các
cách đọc, ghép đáp án, chấm điểm).
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from mcqapp.importers import parse_with_rules

ROOT = Path(__file__).resolve().parent.parent


def _opts(n=4, start="A"):
    return "\n".join(f"{chr(ord(start) + i)}. option {i + 1}" for i in range(n))


def isaca_style() -> bytes:
    """ISACA (CRISC, CISA…): số câu trần, phương án, rồi "X is the correct answer." và lời giải từng phương án."""
    out = ["DOMAIN 1: GOVERNANCE (26%)"]
    for i, ans in enumerate("BDAC", 1):
        out += [f"{i}. Which of the following is MOST important for item {i}?", _opts(),
                f"{ans} is the correct answer.", "Justification:",
                "A. Reason for A.", "B. Reason for B.", "C. Reason for C.", "D. Reason for D."]
    return "\n".join(out).encode()


def key_at_chapter_end() -> bytes:
    """Sách luyện thi thường gặp: câu hỏi cả chương, bảng đáp án dạng "1. C  2. A  3. D" ở cuối chương."""
    out = []
    for ch, key in ((1, "CAD"), (2, "BBA")):
        out.append(f"Chapter {ch}: Topic {ch}")
        out += [f"{i}. Question {i} of chapter {ch}?\n{_opts()}" for i in range(1, 4)]
        out += ["ANSWER KEY", "  ".join(f"{i}. {a}" for i, a in enumerate(key, 1))]
    return "\n".join(out).encode()


def inline_answer_explanation() -> bytes:
    """Đáp án ngay sau câu: "Answer: B" rồi "Explanation: ..."."""
    out = ["Chapter 1: Networks"]
    for i, ans in enumerate("BCA", 1):
        out += [f"Question {i}: What does item {i} do?", _opts(), f"Answer: {ans}", f"Explanation: because {i}."]
    return "\n".join(out).encode()


def vietnamese_style() -> bytes:
    """Sách tiếng Việt: "Câu 1." ... "Đáp án: B" ... "Giải thích: ..."."""
    out = ["CHƯƠNG 1: TỔNG QUAN"]
    for i, ans in enumerate("DBA", 1):
        out += [f"Câu {i}. Nội dung câu hỏi số {i}?", _opts(), f"Đáp án: {ans}", f"Giải thích: lý do {i}."]
    return "\n".join(out).encode()


def questions_right_after_key() -> bytes:
    """Bảng đáp án ngắn, rồi câu hỏi mới chen ngay sau (đánh số nối tiếp) — cách đọc mặc định từng bỏ sót."""
    return "\n".join([
        "Chapter 1: Basics", "1. First?", _opts(3), "2. Second?", _opts(3),
        "Answers", "1. A", "2. B",
        "3. Third question comes right after the key?", _opts(3), "4. Fourth?", _opts(3), "Answer: C",
    ]).encode()


def docx_bold_answers() -> bytes:
    """Word: phương án đúng được in đậm."""
    import docx

    d = docx.Document()
    d.add_paragraph("Chapter 1: Security")
    for i, ans in enumerate("CA", 1):
        d.add_paragraph(f"{i}. Question {i}?")
        for j, lb in enumerate("ABCD"):
            p = d.add_paragraph()
            run = p.add_run(f"{lb}. option {j + 1}")
            run.bold = lb == ans
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def wiley_epub() -> bytes:
    from test_epub import make_wiley_epub

    return make_wiley_epub()


def practice_tests_epub() -> bytes:
    """Kiểu "CISSP Official Practice Tests": mục lục, "Chapter 9 / Practice Test 1", phụ lục đáp án."""
    from test_epub import make_practice_tests_epub

    return make_practice_tests_epub()


# (tên, tên file, hàm tạo, số câu, số câu có đáp án, đáp án theo (số chương, số câu) — None = không kiểm, điểm tối thiểu)
CASES = [
    ("sample Vietnamese book", "sach_mau.txt", lambda: (ROOT / "samples" / "sach_mau.txt").read_bytes(), 9, 9, None, 95),
    ("ISACA style", "isaca.txt", isaca_style, 4, 4, {1: "B", 2: "D", 3: "A", 4: "C"}, 95),
    ("answer key at chapter end", "key.txt", key_at_chapter_end, 6, 6,
     {(1, 1): "C", (1, 2): "A", (1, 3): "D", (2, 1): "B", (2, 2): "B", (2, 3): "A"}, 95),
    ("inline answer + explanation", "inline.txt", inline_answer_explanation, 3, 3, {1: "B", 2: "C", 3: "A"}, 95),
    ("Vietnamese Câu/Đáp án", "vi.txt", vietnamese_style, 3, 3, {1: "D", 2: "B", 3: "A"}, 95),
    ("questions right after answer key", "after.txt", questions_right_after_key, 4, 3,
     {1: "A", 2: "B", 4: "C"}, 80),
    ("Word with bold answers", "bold.docx", docx_bold_answers, 2, 2, {1: "C", 2: "A"}, 95),
    ("Wiley/Sybex EPUB", "wiley.epub", wiley_epub, 4, 4,
     {(1, 1): "D", (1, 2): "B", (2, 1): "A", (2, 2): "B"}, 95),
    ("CISSP Practice Tests EPUB", "pt.epub", practice_tests_epub, 6, 6,
     {(1, 1): "C", (1, 2): "A", (1, 3): "D", (9, 1): "B", (9, 2): "B", (9, 3): "A"}, 95),
]


def _chapter_no(chapter: str) -> int | None:
    import re

    m = re.search(r"(\d+)", chapter or "")
    return int(m.group(1)) if m else None


@pytest.mark.parametrize("name,filename,make,n_q,n_ans,answers,min_score", CASES, ids=[c[0] for c in CASES])
def test_book_style(name, filename, make, n_q, n_ans, answers, min_score):
    res = parse_with_rules(filename, make(), ocr_lang=None)
    qs = res.questions
    assert len(qs) == n_q, f"{name}: found {len(qs)} questions, expected {n_q}"
    assert sum(q.has_answer for q in qs) == n_ans
    assert res.quality.score >= min_score, f"{name}: quality {res.quality.score} — {res.quality.issues}"
    if answers:
        by_key = {}
        for q in qs:
            k = (_chapter_no(q.chapter), q.number) if isinstance(next(iter(answers)), tuple) else q.number
            by_key[k] = "".join(q.answer)
        for k, a in answers.items():
            assert by_key.get(k) == a, f"{name}: question {k} answer {by_key.get(k)!r}, expected {a!r}"


def test_quality_report_flags_a_bad_reading():
    """Kết quả đọc kém (như lần CISSP chỉ 55/1307 câu có đáp án) phải bị chấm điểm thấp và nêu vấn đề."""
    from mcqapp.importers.quality import assess
    from mcqapp.models import Option, ParsedQuestion, ParseResult

    qs = [ParsedQuestion(chapter="Chapter 1", number=n, stem=f"q{n}?", options=[Option("A", "x"), Option("B", "y")],
                         answer=["A"] if n <= 5 else []) for n in list(range(1, 47)) + list(range(1, 20))]
    q = assess(ParseResult(qs))
    assert q.score < 70
    assert any("have an answer" in i for i in q.issues)
    assert any("repeated" in i for i in q.issues)  # 1–19 xuất hiện hai lần: hai danh sách bị gộp
    ch = q.chapters[0]
    assert ch.repeated_numbers == list(range(1, 20)) and ch.answered == 10
