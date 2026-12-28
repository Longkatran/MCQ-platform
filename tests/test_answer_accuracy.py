"""Kiểm soát độ chính xác đáp án: chỉ câu có đáp án chắc chắn mới được luyện tập."""
import sqlite3

from mcqapp import db
from mcqapp.importers.merge import merge_answers
from mcqapp.importers.readers import Page
from mcqapp.importers.rule_parser import parse_pages, parse_text
from mcqapp.importers.verify import AnswerCheck, apply_answer_checks
from mcqapp.models import Option, ParsedQuestion, ParseResult

TWO = "Câu 1. Một?\nA. x\nB. y\nB is the correct answer.\nCâu 2. Hai?\nA. x\nB. y\nA is the correct answer.\n"


def test_text_pdf_answers_are_trusted():
    pages = [Page(1, TWO)]  # chữ thật, không OCR
    r = merge_answers(parse_pages(pages))
    apply_answer_checks(r, pages)
    assert [q.answer for q in r.questions] == [["B"], ["A"]]
    assert r.n_needs_review == 0


def test_ocr_answers_need_two_matching_reads():
    pages = [Page(1, TWO, ocr=True, answer_checks=[
        AnswerCheck("B is the correct answer.", ["B"], True),
        AnswerCheck("A is the correct answer.", ["A"], False, "The two reads of the answer letter disagree (A vs D)", b"png"),
    ])]
    r = merge_answers(parse_pages(pages))
    apply_answer_checks(r, pages)
    q1, q2 = r.questions
    assert not q1.needs_review
    assert q2.needs_review and "disagree" in q2.review_reason and q2.evidence_png == b"png"


def test_ocr_answer_without_check_is_flagged():
    pages = [Page(1, TWO, ocr=True, answer_checks=[AnswerCheck("B is the correct answer.", ["B"], True)])]
    r = merge_answers(parse_pages(pages))
    apply_answer_checks(r, pages)
    assert [q.needs_review for q in r.questions] == [False, True]


def test_conflicting_inline_answer_and_answer_key_is_flagged():
    text = "Câu 1. Một?\nA. x\nB. y\nĐáp án: A\nĐÁP ÁN\n1.B\n"
    q = parse_and_merge(text).questions[0]
    assert q.answer == ["A"] and q.needs_review and "differs from the answer key" in q.review_reason


def test_answer_key_matched_only_by_order_is_flagged():
    # 2 đợt câu hỏi không có tên chương, bảng đáp án ở cuối: chỉ ghép được theo thứ tự → cần kiểm tra
    text = ("1. a?\nA. x\nB. y\n2. b?\nA. x\nB. y\n1. c?\nA. x\nB. y\n2. d?\nA. x\nB. y\n"
            "ĐÁP ÁN\n1.A 2.B\n1.B 2.A\n")
    r = parse_and_merge(text)
    assert [q.answer for q in r.questions] == [["A"], ["B"], ["B"], ["A"]]
    assert all(q.needs_review for q in r.questions)


def parse_and_merge(text):
    return merge_answers(parse_text(text))


def _q(n, needs_review=False):
    return ParsedQuestion(chapter="C1", number=n, stem=f"q{n}?", options=[Option("A", "x"), Option("B", "y")],
                          answer=["A"], needs_review=needs_review, review_reason="OCR" if needs_review else "")


def test_unverified_questions_are_excluded_from_practice_until_confirmed():
    conn = db.connect(":memory:")
    book, _ = db.add_book(conn, "b", "b.pdf", "rules", [_q(1), _q(2, needs_review=True)])
    ids = {q["number"]: q["id"] for q in db.find_questions(conn)}
    assert db.pick_questions(conn, "random", 10) == [ids[1]]
    assert db.count_needs_review(conn) == 1
    db.confirm_answer(conn, ids[2])
    assert sorted(db.pick_questions(conn, "random", 10)) == sorted(ids.values())
    db.report_wrong_answer(conn, ids[1])
    assert db.pick_questions(conn, "random", 10) == [ids[2]]
    # sửa câu hỏi trong Ngân hàng cũng tính là đã kiểm tra
    q = db.get_question(conn, ids[1])
    db.update_question(conn, ids[1], stem=q["stem"], options=q["options"], answer=["B"], explanation="",
                       chapter="C1", topic="", note="")
    assert len(db.pick_questions(conn, "random", 10)) == 2


def test_old_database_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA)
    old.close()
    conn = db.connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(questions)")}
    assert {"needs_review", "review_reason", "evidence_png", "answer_source"} <= cols


def test_scanned_pdf_end_to_end_ocr_and_verification():
    """PDF 'scan' (chữ chuyển thành ảnh) → OCR → đáp án đúng và được xác minh bằng 2 lần đọc."""
    import pytest

    from mcqapp.importers import parse_with_rules
    from mcqapp.importers.readers import ocr_available

    if not ocr_available():
        pytest.skip("máy chưa cài Tesseract")
    import pymupdf

    font = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
    lines = []
    for n, (stem, ans) in enumerate([("Which control is preventive?", "B"), ("What should be done FIRST?", "D"),
                                     ("Who owns the risk?", "A"), ("What is the BEST indicator?", "C")], start=1):
        lines += [f"{n}. {stem}", "A. Option one", "B. Option two", "C. Option three", "D. Option four",
                  f"{ans} is the correct answer.", "Justification:", f"{ans}. Because it is right.", ""]
    src = pymupdf.open()
    page = src.new_page()
    page.insert_font(fontname="F0", fontfile=font)
    y = 60
    for ln in lines:
        page.insert_text((60, y), ln, fontname="F0", fontsize=11)
        y += 18
    # chuyển trang thành ảnh để giả lập bản scan
    pix = page.get_pixmap(dpi=200)
    scan = pymupdf.open()
    scan.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, pixmap=pix)
    r = parse_with_rules("scan.pdf", scan.tobytes(), ocr_lang="eng")
    assert [q.answer for q in r.questions] == [["B"], ["D"], ["A"], ["C"]]
    assert r.n_needs_review == 0, [q.review_reason for q in r.questions]
